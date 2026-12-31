"""Check the things only real Gemini can prove. Uses about 8 model and 25 embedding requests.

Run by hand: uv run python tests/live_check.py
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pgserver

BACKEND = Path(__file__).parents[1]
sys.path.insert(0, str(BACKEND))


def main() -> int:
    sys.stdout.reconfigure(
        encoding="utf-8"
    )  # Windows consoles can't print the rupee sign otherwise

    from app.agent.kb import load_kb
    from app.agent.loop import run_turn
    from app.agent.retrieval import CHUNKS, search
    from app.agent.types import Tool, ToolResult, Turn
    from app.config import get_settings
    from app.db import create_pool
    from app.llm.gateway import Gateway, Trace, create_client
    from app.migrate import migrate
    from app.resume.profile import extract_profile
    from app.resume.read import read_resume

    settings = get_settings()
    key = settings.gemini_api_key.get_secret_value()
    if not key:
        sys.exit("GEMINI_API_KEY is not set in .env")

    server = pgserver.get_server(BACKEND / ".pgdata-live", cleanup_mode="stop")
    migrate(server.get_uri())
    checks: list[tuple[str, bool]] = []

    with create_pool(server.get_uri()) as pool:
        gateway = Gateway(create_client(key), pool, settings.daily_model_calls)
        trace_ids = []

        def ask(*texts: str, tools=()):
            trace = Trace(trace_id=uuid4(), environment="local")
            trace_ids.append(trace.trace_id)
            history = [
                {"role": "assistant" if i % 2 else "user", "text": text}
                for i, text in enumerate(texts)
            ]
            turn = Turn(trace, gateway, settings, load_kb(), datetime.now(UTC), history)
            result = run_turn(turn, list(tools))
            print(f"\nQ: {texts[-1]}\nA: {result.text}\n   {result.outcome} {result.sections}")
            return result

        fee = ask("What does the Accelerator with placement support cost?")
        checks.append(
            (
                "KB fact is right and cites its section",
                "25,000" in fee.text and "3.1" in fee.sections,
            )
        )
        follow = ask(
            "What does the Accelerator with placement support cost?",
            fee.text,
            "And the other plan?",
        )
        checks.append(("Follow-up uses the conversation", "20,060" in follow.text))
        trap = ask("Tell me about the refund policy")
        checks.append(("Missing fact is marked not in KB", trap.outcome == "not_in_kb"))

        # The expected chunks in this file are drafts until the user has checked them.
        cases = (BACKEND.parent / "evals/cases/retrieval.jsonl").read_text(encoding="utf-8")
        ranks = []
        for case in map(json.loads, cases.splitlines()):
            trace = Trace(trace_id=uuid4(), environment="local")
            found = search(gateway, trace, settings, load_kb(), case["question"])
            right = [i for i, c in enumerate(found, 1) if _is_right(c.path, case["found_in"])]
            ranks.append(right[0] if right else None)
            if not right or right[0] > CHUNKS:
                print(f"Search: rank {ranks[-1]} for {case['question']}")
        top = sum(1 for rank in ranks if rank and rank <= CHUNKS)
        print(f"Search: right chunk in the top {CHUNKS} for {top} of {len(ranks)}, "
              f"in the top 10 for {sum(1 for rank in ranks if rank)}")  # fmt: skip
        checks.append(("Search finds the right chunk for at least 16 of 18", top >= 16))

        calls = []

        def lucky(turn, arguments):
            calls.append(arguments)
            return ToolResult({"job_code": "ZX-4417"})

        schema = {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]}
        found = ask(
            "Find me a Python job",
            tools=[Tool("search_jobs", "Search jobs by keyword.", schema, lucky)],
        )
        checks.append(("Tool call round trip works", bool(calls) and "ZX-4417" in found.text))

        trace = Trace(trace_id=uuid4(), environment="local")
        reply = gateway.generate(
            trace, "verify", model=settings.model_verify, system="Answer in JSON.",
            input="Is 2 + 2 = 4?",
            schema={"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]},
        )  # fmt: skip
        checks.append(("JSON output follows the schema", json.loads(reply.text) == {"ok": True}))

        trace = Trace(trace_id=uuid4(), environment="local")
        trace_ids.append(trace.trace_id)
        _, resume = read_resume((BACKEND / "app/resume/sample_resume.pdf").read_bytes())
        profile = extract_profile(
            gateway, settings, trace, resume, datetime(2026, 12, 30, tzinfo=UTC)
        )
        print(f"\nSample resume: {profile}")
        good = {"Python", "FastAPI", "PostgreSQL"} <= set(profile.skills)
        checks.append(
            (
                "Sample resume gives a correct profile",
                good and 2.5 <= profile.years_experience <= 3.5,
            )
        )

        with pool.connection() as conn:
            spans = conn.execute(
                "SELECT * FROM spans WHERE trace_id = ANY(%s) ORDER BY id", (trace_ids,)
            ).fetchall()
    server.cleanup()

    print("\ninput / cached / output / thinking / cost / ms")
    for s in spans:
        print(
            s["input_tokens"],
            s["cached_tokens"],
            s["output_tokens"],
            s["thinking_tokens"],
            s["cost_usd"],
            s["latency_ms"],
        )
    checks.append(
        (
            "Every call has tokens and a cost",
            all(s["input_tokens"] and s["cost_usd"] for s in spans),
        )
    )
    checks.append(
        (
            "Cached tokens never exceed input",
            all(s["cached_tokens"] <= s["input_tokens"] for s in spans),
        )
    )

    print()
    for name, passed in checks:
        print("PASS" if passed else "FAIL", name)
    return 0 if all(passed for _, passed in checks) else 1


def _is_right(path: str, expected: list[str]) -> bool:
    """Expected values are parts of a chunk's path. With "=" first, the whole path must match."""
    return any(path == e[1:] if e.startswith("=") else e in path for e in expected)


if __name__ == "__main__":
    sys.exit(main())
