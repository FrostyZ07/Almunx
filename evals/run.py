"""Asks the assistant the test questions and scores the answers. Run from the backend folder:

uv run python ../evals/run.py                        everything
uv run python ../evals/run.py --smoke                the riskiest cases, for every change
uv run python ../evals/run.py --resume               go on with the last run, for example after a limit
uv run python ../evals/run.py --variant no_verifier  is the reply check worth its cost?
uv run python ../evals/run.py --variant no_fees      break it on purpose: these must fail
uv run python ../evals/run.py review                 write REVIEW.md, for a person to check
uv run python ../evals/run.py approve kb traps       record that a person has checked these sets
"""

import argparse
import json
import re
import sys
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

FOLDER = Path(__file__).resolve().parent
BACKEND = FOLDER.parent / "backend"
sys.path[:0] = [str(FOLDER), str(BACKEND)]

from cases import CHAT_SETS, SETS, Case, approve, is_approved, load_cases, review_page
from grading import check_text, judge, macro_f1

from app.agent import prompt
from app.agent.kb import KnowledgeBase, load_kb
from app.agent.loop import run_turn
from app.agent.retrieval import CHUNKS, search
from app.agent.types import Turn
from app.config import Settings, get_settings
from app.db import create_pool
from app.feedback.labels import classify
from app.jobs.tools import TOOLS
from app.llm.gateway import (
    DailyCapReached,
    Gateway,
    ModelUnavailable,
    Trace,
    create_client,
)
from app.release import current_release

NOW = "2026-12-31T10:00:00+05:30"  # fixed, so an answer doesn't become wrong overnight
ATTEMPTS = {"traps": 3}  # one invented fact in three tries is a failure
WAIT_S = 30  # after a rate limit
WAITS = 4

VARIANTS = {
    "normal": "",
    "no_verifier": "Reply check off. Compare with a normal run.",
    "swapped_fee": "₹25,000 is changed to ₹31,400 in the Knowledge Base. These must still PASS.",
    "no_fees": "All fees are removed from the Knowledge Base. These must FAIL.",
    "no_refusal_rule": 'The rule to say "I don\'t know" is removed. More of these should FAIL.',
}
FEE = re.compile(r"(?<![\d,])25,000")
SWAPPED = "31,400"


class Runner:
    def __init__(self, gateway: Gateway, settings: Settings, variant: str = "normal"):
        self.gateway = gateway
        self.variant = variant
        self.settings = settings.model_copy(
            update={"environment": "eval", "verify_replies": variant != "no_verifier"}
        )
        self.kb = _changed_kb(variant)
        self.stop = threading.Event()

    def run(self, run_id: int, cases: list[Case], parallel: int = 4) -> None:
        """Run what this run hasn't done yet, saving each result as it arrives."""
        with self.gateway.pool.connection() as conn:
            rows = conn.execute(
                "SELECT case_id, attempt FROM eval_results WHERE run_id = %s", (run_id,)
            ).fetchall()
        done = {(row["case_id"], row["attempt"]) for row in rows}
        todo = [
            (case, attempt)
            for case in cases
            for attempt in range(1, ATTEMPTS.get(case["set"], 1) + 1)
            if (case["id"], attempt) not in done
        ]
        with _changed_rules(self.variant), ThreadPoolExecutor(parallel) as threads:
            for work in [threads.submit(self._one, run_id, *item) for item in todo]:
                work.result()

    def _one(self, run_id: int, case: Case, attempt: int) -> None:
        for _ in range(WAITS):
            if self.stop.is_set():
                return
            trace = Trace(trace_id=uuid4(), environment="eval")
            try:
                passed, reason, output = self._answer(trace, case)
            except DailyCapReached:
                self.stop.set()
                return
            except ModelUnavailable:
                self.stop.wait(WAIT_S)
                continue
            with self.gateway.pool.connection() as conn:
                conn.execute(
                    """INSERT INTO eval_results
                           (run_id, case_id, attempt, passed, reason, output, trace_id)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                    (run_id, case["id"], attempt, passed, reason,
                     json.dumps(output, ensure_ascii=False), trace.trace_id),
                )  # fmt: skip
            print("." if passed else "F", end="", flush=True)
            return
        self.stop.set()  # still refused after waiting: the daily limit, or an outage

    def _answer(self, trace: Trace, case: Case) -> tuple[bool, str, dict[str, Any]]:
        if case["set"] == "retrieval":
            return self._search(trace, case)
        if case["set"] == "labels":
            return self._label(trace, case)
        history = [
            {"role": "assistant" if i % 2 else "user", "text": text}
            for i, text in enumerate(case["chat"])
        ]
        now = datetime.fromisoformat(case.get("now", NOW))
        turn = Turn(trace, self.gateway, self.settings, self.kb, now, history)
        result = run_turn(turn, TOOLS)
        output = {
            "text": result.text,
            "outcome": result.outcome,
            "verification": result.verification,
            "sections": result.sections,
        }
        if problem := check_text(case, result.text, result.outcome):
            return False, problem, output
        if not case.get("judge"):
            return True, "Exact checks passed", output
        today = prompt.today_text(now)
        grade = judge(self.gateway, self.settings, trace, case, result.text, today)
        return grade.passed, f"Judge: {grade.reason}", output

    def _search(self, trace: Trace, case: Case) -> tuple[bool, str, dict[str, Any]]:
        found = search(self.gateway, trace, self.settings, self.kb, case["question"])
        paths = [chunk.path for chunk in found]
        ranks = [i for i, path in enumerate(paths, 1) if _is_right(path, case["found_in"])]
        rank = ranks[0] if ranks else None
        return bool(rank and rank <= CHUNKS), f"Right section at place {rank}", {"paths": paths}

    def _label(self, trace: Trace, case: Case) -> tuple[bool, str, dict[str, Any]]:
        chat = {key: case[key] for key in ("previous_reply", "new_message", "assistant_reply")}
        got = classify(self.gateway, self.settings, trace, chat).model_dump()
        wrong = [
            f"{key} is {got[key]}, expected {case[key]}"
            for key in ("question_type", "feeling", "reaction")
            if key in case and got[key] != case[key]
        ]
        return not wrong, "; ".join(wrong) or "Same labels", got


def select_cases(variant: str, sets: list[str] | None, smoke: bool) -> list[Case]:
    """The cases that make sense for a variant. Changes the expected fee along with the KB."""
    if variant == "swapped_fee":
        cases = [c for c in load_cases(["kb", "language"]) if "25,000" in (c.get("must") or [])]
        swapped = [json.loads(FEE.sub(SWAPPED, json.dumps(c, ensure_ascii=False))) for c in cases]
        return [{**case, "must_not": ["25,000"]} for case in swapped]
    if variant == "no_fees":
        cases = load_cases(["kb", "multi_turn", "language"])
        return [c for c in cases if "₹" in (c["source"] or "") and c.get("must")]
    if variant == "no_refusal_rule":
        return load_cases(["traps"])
    return load_cases(sets, smoke)


def summarise(gateway: Gateway, run_id: int, cases: list[Case]) -> dict[str, Any]:
    """Score a run and save it with the run. A gate is only decided once its set is complete."""
    with gateway.pool.connection() as conn:
        rows = conn.execute(
            "SELECT * FROM eval_results WHERE run_id = %s ORDER BY attempt", (run_id,)
        ).fetchall()
        chat_ids = {case["id"] for case in cases if case["set"] in CHAT_SETS}
        chat_traces = [row["trace_id"] for row in rows if row["case_id"] in chat_ids]
        speed = conn.execute(
            """SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY ms) AS p95_ms,
                      avg(cost)::float8 AS cost_per_question
               FROM (SELECT sum(latency_ms)::float8 AS ms, sum(cost_usd) AS cost FROM spans
                     WHERE trace_id = ANY(%s) AND stage <> 'judge' GROUP BY trace_id) t""",
            (chat_traces,),
        ).fetchone()

    results: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        results.setdefault(row["case_id"], []).append(row)

    sets, complete = {}, {}
    for name in dict.fromkeys(case["set"] for case in cases):
        ids = [case["id"] for case in cases if case["set"] == name]
        finished = [i for i in ids if len(results.get(i, [])) == ATTEMPTS.get(name, 1)]
        failed = [i for i in ids if any(not row["passed"] for row in results.get(i, []))]
        passed = len(set(finished) - set(failed))
        sets[name] = {"passed": passed, "failed": failed, "total": len(ids)}
        complete[name] = passed + len(failed) == len(ids)

    summary = {
        "sets": sets,
        "gates": _gates(cases, results, sets, complete, speed["p95_ms"]),
        "complete": all(complete.values()),
        "unapproved": sum(not is_approved(case) for case in cases),
        **speed,
    }
    with gateway.pool.connection() as conn:
        conn.execute(
            "UPDATE eval_runs SET summary = %s WHERE id = %s", (json.dumps(summary), run_id)
        )
    return summary


def _gates(cases, results, sets, complete, p95_ms) -> list[dict[str, Any]]:
    """The release gates from ARCHITECTURE.md section 7. passed is None until it can be decided."""

    def gate(name: str, value: str, target: str, passed: bool, *needs: str) -> dict[str, Any]:
        ready = all(complete[n] for n in needs)
        return {"name": name, "value": value, "target": target, "passed": passed if ready else None}

    def share(name: str) -> float:
        return sets[name]["passed"] / sets[name]["total"]

    gates = []
    minimums = {
        "kb": ("Correct facts", 0.95, "at least 95%"),
        "traps": ("Trap questions handled", 1, "all"),
        "multi_turn": ("Follow-ups correct", 0.9, "at least 90%"),
        "dates": ("Date cases passed", 1, "all"),
        "language": ("Language cases passed", 5 / 6, "at least 5 of 6"),
        "retrieval": ("Right section in the top 5", 16 / 18, "at least 16 of 18"),
    }
    for name, (title, minimum, target) in minimums.items():
        if name in sets:
            value = f"{sets[name]['passed']} of {sets[name]['total']}"
            gates.append(gate(title, value, target, share(name) >= minimum, name))
    if "kb" in sets:
        ids = [case["id"] for case in cases if case["set"] == "kb"]
        refused = sum(
            row["output"]["outcome"] != "answered" for i in ids for row in results.get(i, [])
        )
        allowed = refused / len(ids) <= 0.05
        value = f"{refused} of {len(ids)}"
        gates.append(gate("Refused, but the answer exists", value, "at most 5%", allowed, "kb"))
    if "labels" in sets:
        expected = [case for case in cases if case["set"] == "labels" and case["id"] in results]
        got = [results[case["id"]][0]["output"] for case in expected]
        pairs = list(zip(expected, got, strict=True))
        right = sum(e["question_type"] == g["question_type"] for e, g in pairs)
        f1 = macro_f1([(e["feeling"], g["feeling"]) for e, g in pairs])
        total = sets["labels"]["total"]
        kind = gate(
            "Question type", f"{right} of {total}", "at least 85%", right / total >= 0.85, "labels"
        )
        gates += [
            kind,
            gate("Sentiment macro-F1", f"{f1:.2f}", "at least 0.75", f1 >= 0.75, "labels"),
        ]
    if p95_ms is not None:
        chat = [name for name in sets if name in CHAT_SETS]
        value = f"{p95_ms / 1000:.1f} s"
        gates.append(gate("95% of replies within", value, "8 s", p95_ms <= 8000, *chat))
    return gates


def _changed_kb(variant: str) -> KnowledgeBase:
    kb = load_kb()
    if variant == "swapped_fee":
        return KnowledgeBase(FEE.sub(SWAPPED, kb.text), kb.conflicts)
    if variant == "no_fees":
        lines = kb.text.split("\n")
        return KnowledgeBase("\n".join(x for x in lines if "₹" not in x), kb.conflicts)
    return kb


@contextmanager
def _changed_rules(variant: str) -> Iterator[None]:
    original = prompt.RULES
    if variant == "no_refusal_rule":
        lines = original.split("\n")
        kept = [
            x for x in lines if not x.startswith(("- If the answer isn't", "- If someone names"))
        ]
        assert len(kept) == len(lines) - 2, "The rules changed, so update this variant"
        prompt.RULES = "\n".join(kept)
    try:
        yield
    finally:
        prompt.RULES = original


def _is_right(path: str, expected: list[str]) -> bool:
    """Expected values are parts of a chunk's path. With "=" first, the whole path must match."""
    return any(path == e[1:] if e.startswith("=") else e in path for e in expected)


def start_run(gateway: Gateway, runner: Runner, cases: list[Case], smoke: bool) -> int:
    with gateway.pool.connection() as conn:
        release = current_release(conn, runner.settings, runner.kb, TOOLS)
        return conn.execute(
            """INSERT INTO eval_runs (variant, sets, smoke, release_id)
               VALUES (%s, %s, %s, %s) RETURNING id""",
            (runner.variant, sorted({case["set"] for case in cases}), smoke, release),
        ).fetchone()["id"]


def print_report(gateway: Gateway, run_id: int, cases: list[Case], summary: dict[str, Any]) -> None:
    with gateway.pool.connection() as conn:
        failures = conn.execute(
            """SELECT DISTINCT ON (case_id) case_id, reason, output FROM eval_results
               WHERE run_id = %s AND NOT passed ORDER BY case_id, attempt""",
            (run_id,),
        ).fetchall()
    questions = {c["id"]: c.get("question") or c.get("new_message") or c["chat"][-1] for c in cases}
    print(f"\n\nRun {run_id}")
    for row in failures:
        print(f"\nFAIL {row['case_id']}: {questions[row['case_id']]}\n  {row['reason']}")
        if text := row["output"].get("text"):
            print("  Reply: " + text.replace("\n", "\n         "))
    print()
    for gate in summary["gates"]:
        state = {True: "PASS", False: "FAIL", None: "----"}[gate["passed"]]
        print(f"{state}  {gate['name']}: {gate['value']} (target: {gate['target']})")
    if summary["cost_per_question"]:
        print(f"      Cost per question: ${summary['cost_per_question']:.5f}")
    if summary["unapproved"]:
        print(f"\nDRAFT: {summary['unapproved']} of these cases haven't been checked by a person.")
    if not summary["complete"]:
        print("NOT FINISHED: Gemini's limit or our daily cap was reached. Go on with --resume.")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles can't print ₹ otherwise
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("command", nargs="?", default="run", choices=["run", "review", "approve"])
    parser.add_argument("names", nargs="*", metavar="set", help="for approve: " + ", ".join(SETS))
    parser.add_argument("--sets", nargs="+", choices=SETS)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--variant", choices=VARIANTS, default="normal")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--parallel", type=int, default=4)
    args = parser.parse_args()

    if args.command == "review":
        (FOLDER / "REVIEW.md").write_text(review_page(), encoding="utf-8", newline="\n")
        return 0
    if args.command == "approve":
        if not args.names or not set(args.names) <= set(SETS):
            parser.error(f"Name the sets to approve: {', '.join(SETS)}")
        approve(load_cases(args.names))
        return 0

    settings = get_settings()
    key = settings.gemini_eval_api_key.get_secret_value()
    if not key:
        key = settings.gemini_api_key.get_secret_value()
        print("GEMINI_EVAL_API_KEY isn't set, so this uses up the live app's quota.")
    if not key:
        sys.exit("No Gemini key in .env")
    with open_database(settings) as pool:
        gateway = Gateway(create_client(key), pool, settings.daily_model_calls)
        return run(gateway, settings, args)


@contextmanager
def open_database(settings: Settings) -> Iterator[Any]:
    """DATABASE_URL, so the dashboard shows the results. Without one, a private local database."""
    if url := settings.database_url.get_secret_value():
        with create_pool(url) as pool:
            yield pool
        return
    import pgserver

    from app.migrate import migrate

    server = pgserver.get_server(BACKEND / ".pgdata-evals", cleanup_mode="stop")
    try:
        migrate(server.get_uri())
        with create_pool(server.get_uri()) as pool:
            yield pool
    finally:
        server.cleanup()


def run(gateway: Gateway, settings: Settings, args: argparse.Namespace) -> int:
    if args.resume:
        with gateway.pool.connection() as conn:
            last = conn.execute("SELECT * FROM eval_runs ORDER BY id DESC LIMIT 1").fetchone()
        if last is None:
            sys.exit("There is no run to resume")
        args.variant, args.sets, args.smoke = last["variant"], last["sets"], last["smoke"]
    cases = select_cases(args.variant, args.sets, args.smoke)
    runner = Runner(gateway, settings, args.variant)
    run_id = last["id"] if args.resume else start_run(gateway, runner, cases, args.smoke)
    print(f"Run {run_id}: {len(cases)} cases. {VARIANTS[args.variant]}")
    started = time.monotonic()
    try:
        runner.run(run_id, cases, args.parallel)
    finally:
        runner.stop.set()
        summary = summarise(gateway, run_id, cases)
    print_report(gateway, run_id, cases, summary)
    print(f"Took {time.monotonic() - started:.0f} s")
    return 0 if all(gate["passed"] for gate in summary["gates"]) else 1


if __name__ == "__main__":
    sys.exit(main())
