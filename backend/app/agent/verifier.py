"""Batch 2 owns this file and fills in review()."""

from app.agent.types import Review, Turn


def review(turn: Turn, draft: str) -> Review:
    """Check a draft, tags included, against turn.chunks and turn.evidence before the user sees it."""
    return Review("unverified")
