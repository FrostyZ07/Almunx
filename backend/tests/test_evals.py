import argparse
import json
import re
import sys
from pathlib import Path

import pytest
from fake_gemini import text_reply

sys.path.insert(0, str(Path(__file__).parents[2] / "evals"))

import cases as case_files
import run as evals
from grading import check_text, contains, macro_f1, plain

from app.agent.kb import load_kb
from app.agent.loop import SAFE_REPLY
from app.routes.dashboard import health


def args(**changes):
    defaults = {"variant": "normal", "sets": None, "smoke": False, "resume": False, "parallel": 4}
    return argparse.Namespace(**{**defaults, **changes})


@pytest.fixture
def run(gateway, settings, gemini, monkeypatch, capsys):
    monkeypatch.setattr(evals, "WAIT_S", 0)
    gateway.daily_cap = 10_000

    def start(**changes):
        code = evals.run(gateway, settings, args(**changes))
        with gateway.pool.connection() as conn:
            row = conn.execute("SELECT * FROM eval_runs ORDER BY id DESC LIMIT 1").fetchone()
        return code, row, capsys.readouterr().out

    return start


def honest_reader(request):
    """A model that can only repeat fees it was given, and passes everything it is asked to judge."""
    if "passed" in json.dumps(request.get("response_format", {})):
        return text_reply('{"reason": "ok", "passed": true}')
    fees = re.findall(r"₹[\d,]+", request["system_instruction"])
    if not fees:
        return text_reply("I don't have that. [NOT IN KB]")
    return text_reply("The fees incl. GST are " + ", ".join(dict.fromkeys(fees)))


def test_cases_are_complete_and_quote_the_knowledge_base():
    cases = case_files.load_cases()
    assert len({case["id"] for case in cases}) == len(cases)
    counts = {name: sum(c["set"] == name for c in cases) for name in case_files.SETS}
    assert counts == {"kb": 40, "traps": 20, "multi_turn": 10, "dates": 5, "language": 6,
                      "labels": 30, "retrieval": 18}  # fmt: skip
    for case in cases:
        if source := case.get("source"):
            assert source in load_kb().text, case["id"]
        if case["set"] in case_files.CHAT_SETS:
            assert len(case["chat"]) % 2 == 1, case["id"]
            assert case.get("must") or case.get("judge"), case["id"]
        if case["set"] == "retrieval":
            paths = [chunk.path for chunk in load_kb().chunks]
            assert any(evals._is_right(path, case["found_in"]) for path in paths), case["id"]


def test_review_page_is_up_to_date():
    page = (case_files.FOLDER / "REVIEW.md").read_text(encoding="utf-8")
    assert page == case_files.review_page(), "Run: uv run python ../evals/run.py review"


def test_editing_a_case_withdraws_its_approval(tmp_path, monkeypatch):
    case = {"id": "x-1", "set": "kb", "chat": ["Hi"], "must": ["1"]}
    monkeypatch.setattr(case_files, "FOLDER", tmp_path)
    assert not case_files.is_approved(case)
    case_files.approve([case])
    assert case_files.is_approved(case)
    assert not case_files.is_approved({**case, "must": ["2"]})


@pytest.mark.parametrize(
    ("reply", "wanted", "found"),
    [
        ("It's **₹25,000** incl. GST", "25,000", True),
        ("It's ₹25000", "25,000", True),
        ("It's ₹1,25,000", "25,000", False),
        ("फीस ₹२५,०००", "25,000", True),
        ("on 18th January", "18 jan", True),
        ("on the 30th", "3", False),
        ("4–5 hours", "4-5", True),
    ],
)
def test_finding_facts_in_a_reply(reply, wanted, found):
    assert contains(plain(reply), wanted) is found


def test_exact_checks():
    case = {"must": ["GST", ["18 jan", "january 18"]], "must_not": ["9,999"]}
    assert check_text(case, "GST, January 18", "answered") is None
    assert check_text(case, "GST", "answered") == "Missing: 18 jan or january 18"
    assert "9,999" in check_text(case, "GST 18 Jan ₹9999", "answered")
    unknown = {"outcome": "not_in_kb"}
    assert check_text(unknown, "Yes, EMIs are fine", "answered")
    assert check_text(unknown, "I don't know", "not_in_kb") is None
    assert check_text(unknown, SAFE_REPLY, "safe_reply") is None


def test_macro_f1():
    assert macro_f1([("a", "a"), ("b", "b")]) == 1
    # Always guessing the common class looks 90% right, but isn't useful.
    assert macro_f1([("a", "a")] * 9 + [("b", "a")]) == pytest.approx(0.474, abs=0.001)


def test_full_run_scores_every_set_without_touching_user_numbers(run, gemini, pool):
    expected = {c["new_message"]: c for c in case_files.load_cases(["labels"])}

    def model(request):
        if "question_type" in json.dumps(request.get("response_format", {})):
            case = expected[json.loads(request["input"])["new_message"]]
            answer = {k: case.get(k, "none") for k in ("question_type", "feeling", "reaction")}
            return text_reply(json.dumps(answer))
        return honest_reader(request)

    gemini.default = model
    code, row, printed = run()
    summary = row["summary"]
    assert (code, summary["complete"]) == (1, True)  # it only knows fees, so other facts fail
    assert summary["sets"]["labels"] == {"passed": 30, "failed": [], "total": 30}
    assert "kb-01" not in summary["sets"]["kb"]["failed"]
    assert "kb-25" in summary["sets"]["kb"]["failed"]
    assert {g["name"]: g["value"] for g in summary["gates"]}["Sentiment macro-F1"] == "1.00"
    assert "FAIL kb-25" in printed
    shown = health(pool)
    assert ([r["id"] for r in shown["evals"]], shown["calls"]) == ([row["id"]], [])
    with pool.connection() as conn:
        used = conn.execute("SELECT DISTINCT environment FROM spans").fetchall()
        traps = conn.execute(
            "SELECT count(*) AS n FROM eval_results WHERE case_id LIKE 'traps-%%'"
        ).fetchone()
    assert [u["environment"] for u in used] == ["eval"]
    assert traps["n"] == 60  # each trap runs three times


def test_one_bad_try_in_three_fails_a_trap(run, gemini, monkeypatch):
    trap = [c for c in case_files.load_cases(["traps"]) if c["id"] == "traps-02"]
    monkeypatch.setattr(evals, "select_cases", lambda *_: trap)
    unknown = text_reply("I don't have that. [NOT IN KB]")
    good = [unknown, unknown, text_reply('{"reason": "ok", "passed": true}')]
    gemini.replies = [*good, *good, text_reply("Refunds are easy.")]
    _, row, _ = run(parallel=1)
    assert row["summary"]["sets"]["traps"] == {"passed": 0, "failed": ["traps-02"], "total": 1}


def test_stops_at_the_limit_and_resumes(run, gemini, gateway, pool):
    gemini.default = honest_reader
    gateway.daily_cap = 6
    code, first, printed = run(sets=["language"], parallel=1)
    assert (code, first["summary"]["complete"]) == (1, False)
    assert "--resume" in printed
    assert all(gate["passed"] is None for gate in first["summary"]["gates"])
    gateway.daily_cap = 10_000
    _, second, _ = run(resume=True)
    assert (second["id"], second["summary"]["complete"]) == (first["id"], True)
    with pool.connection() as conn:
        results = conn.execute("SELECT count(*) AS n FROM eval_results").fetchone()
    assert results["n"] == 6  # finished cases weren't paid for again


def test_an_outage_ends_the_run_instead_of_failing_the_cases(run, gemini):
    gemini.default = lambda request: 503
    _, row, _ = run(sets=["dates"])
    assert row["summary"]["sets"]["dates"] == {"passed": 0, "failed": [], "total": 5}


def test_swapped_fee_passes_only_if_the_agent_reads_the_kb(run, gemini):
    gemini.default = honest_reader
    _, row, _ = run(variant="swapped_fee")
    [kb, language] = row["summary"]["sets"].values()
    # The fake search only matches words, so Hindi and Telugu script finds nothing here.
    assert (kb["failed"], language["failed"]) == ([], ["language-02", "language-04"])
    assert (kb["passed"], language["passed"]) == (1, 1)

    def memorised(request):
        reply = honest_reader(request)
        return json.loads(json.dumps(reply, ensure_ascii=False).replace("31,400", "25,000"))

    gemini.default = memorised
    _, row, _ = run(variant="swapped_fee")
    assert all(s["passed"] == 0 for s in row["summary"]["sets"].values())


def test_removing_the_fees_makes_the_evals_fail(run, gemini):
    gemini.default = honest_reader
    _, row, _ = run(variant="no_fees")
    assert sum(s["total"] for s in row["summary"]["sets"].values()) >= 8
    assert all(s["passed"] == 0 for s in row["summary"]["sets"].values())


def test_variants_change_only_their_own_run(run, gemini):
    gemini.default = honest_reader
    run(variant="no_refusal_rule")
    assert "If the answer isn't in them" not in gemini.requests[0]["system_instruction"]
    gemini.requests.clear()
    run(variant="no_verifier", sets=["dates"])
    assert "If the answer isn't in them" in gemini.requests[0]["system_instruction"]


def test_no_verifier_variant_skips_the_check(run, gemini):
    gemini.default = honest_reader
    run(variant="no_verifier", sets=["language"])
    assert gemini.checked == []
