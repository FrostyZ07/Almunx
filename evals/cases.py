"""Loads the test cases, and keeps track of which ones a person has checked."""

import hashlib
import json
from pathlib import Path
from typing import Any

FOLDER = Path(__file__).parent
SETS = {
    "kb": "Knowledge Base facts",
    "traps": "Traps and missing facts",
    "multi_turn": "Follow-up questions",
    "dates": "Dates",
    "language": "Languages",
    "labels": "Question type and sentiment",
    "retrieval": "Search finds the right section",
}
CHAT_SETS = ("kb", "traps", "multi_turn", "dates", "language")

Case = dict[str, Any]


def load_cases(sets: list[str] | None = None, smoke: bool = False) -> list[Case]:
    cases = []
    for name in sets or SETS:
        lines = (FOLDER / "cases" / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
        cases += [{**json.loads(line), "set": name} for line in lines]
    return [case for case in cases if case.get("smoke")] if smoke else cases


def fingerprint(case: Case) -> str:
    return hashlib.sha256(json.dumps(case, sort_keys=True).encode()).hexdigest()[:12]


def is_approved(case: Case) -> bool:
    """False again as soon as the case is edited."""
    return _approved().get(case["id"]) == fingerprint(case)


def approve(cases: list[Case]) -> None:
    approved = _approved() | {case["id"]: fingerprint(case) for case in cases}
    text = json.dumps(dict(sorted(approved.items())), indent=1) + "\n"
    (FOLDER / "approved.json").write_text(text, encoding="utf-8", newline="\n")


def _approved() -> dict[str, str]:
    path = FOLDER / "approved.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def review_page() -> str:
    """All cases as Markdown, for a person to check."""
    parts = [
        "# Test questions to check\n",
        "Made by `run.py review` from the files in `cases/`. Edit those, not this page.\n",
        "**Is each expected answer right?** The quote is where it comes from in the Knowledge Base.\n",
    ]
    for name, title in SETS.items():
        parts.append(f"\n## {title} (`{name}`)\n")
        parts += [_describe(case) for case in load_cases([name])]
    return "\n".join(parts) + "\n"


def _describe(case: Case) -> str:
    if case["set"] == "retrieval":
        places = " or ".join(place.lstrip("=") for place in case["found_in"])
        return f"- **{case['id']}** {case['question']} → {places}"
    if case["set"] == "labels":
        before = f" (after: “{case['previous_reply']}”)" if case["previous_reply"] else ""
        return (
            f"- **{case['id']}** {case['new_message']}{before} → "
            f"{case['question_type']}, {case['feeling']}"
        )
    chat = " / ".join(text.replace("\n", " ") for text in case["chat"])
    lines = [f"- **{case['id']}** {chat}"]
    if when := case.get("now"):
        lines.append(f"  - Pretend date: {when[:10]}")
    if must := case.get("must"):
        lines.append(f"  - Must contain: {', '.join(_either(group) for group in must)}")
    if judge := case.get("judge"):
        lines.append(f"  - Must be true: {judge}")
    if source := case.get("source"):
        quote = " ".join(source.replace("|", " ").replace("*", "").split())
        lines.append(f"  - Knowledge Base: “{quote}”")
    return "\n".join(lines)


def _either(group: str | list[str]) -> str:
    return group if isinstance(group, str) else " or ".join(group)
