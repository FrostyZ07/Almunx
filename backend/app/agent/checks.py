"""Exact checks that need no model: numbers, links and section tags."""

import re
import unicodedata

from app.agent.prompt import CONTACT, SECTION_TAG, today_text
from app.agent.types import Turn

# 1,25,000 and 7:30 and 2.5 are one number each. A full stop or comma at the end isn't included.
NUMBER = re.compile(r"\d+(?:[,.:]\d+)*")
LINK = re.compile(
    r"(?:https?://|www\.)[^\s<>()\[\]]+"
    r"|[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
    r"|\b[\w-]+(?:\.[\w-]+)*\.(?:com|in|org|net|io|ai|co|dev|app)\b(?:/[^\s<>()\[\]]*)?",
    re.IGNORECASE,
)
# Small counts and clock hours are too common to check by code. The model check covers them.
SMALLEST_CHECKED = 13


def find_problem(turn: Turn, draft: str) -> str | None:
    """Say what is wrong with a draft, or None if every number, link and tag has a source."""
    sections = {chunk.section for chunk in turn.chunks}
    cited = set(SECTION_TAG.findall(draft))
    if cited and not cited & sections:
        return "It cites Knowledge Base sections that you were not given."

    text = SECTION_TAG.sub("", draft)
    evidence = _evidence(turn)

    known_links = {_link(m) for m in LINK.findall(evidence)}
    if unknown := sorted({m for m in LINK.findall(text) if _link(m) not in known_links}):
        return (
            f"These links or addresses are not in the information you have: {', '.join(unknown)}."
        )

    known_numbers = _numbers(evidence)
    if unknown := sorted(_numbers(LINK.sub(" ", text)) - known_numbers):
        return f"These numbers are not in the information you have: {', '.join(unknown)}."
    return None


def _evidence(turn: Turn) -> str:
    """Everything a number or link may come from, including what the person wrote themselves.

    A number the person made up can be repeated to correct it. Agreeing with it is for the model
    check to catch.
    """
    return "\n".join(
        [
            *(f"{chunk.path}\n{chunk.text}" for chunk in turn.chunks),
            *turn.evidence,
            *(message["text"] for message in turn.history),
            turn.profile or "",
            CONTACT,
            today_text(turn.now),
        ]
    )


def _numbers(text: str) -> set[str]:
    """Numbers without their commas and leading zeros, in ordinary digits."""
    found = set()
    for match in NUMBER.findall(text):
        plain = "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in match)
        plain = re.sub(r"\.0+$", "", plain.replace(",", ""))
        if plain.isdigit():
            if int(plain) < SMALLEST_CHECKED:
                continue
            plain = str(int(plain))
        found.add(plain)
    return found


def _link(link: str) -> str:
    link = re.sub(r"^(?:https?://)?(?:www\.)?", "", link.lower())
    return link.rstrip("/.,;:!?*'\"")
