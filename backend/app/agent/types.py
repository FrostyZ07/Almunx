"""Shapes shared by the agent loop, its tools and the verifier. Described in CONTRACTS.md."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from app.agent.kb import Chunk, KnowledgeBase
from app.config import Settings
from app.llm.gateway import Gateway, Trace


@dataclass
class Turn:
    """Everything known while answering one message."""

    trace: Trace
    gateway: Gateway
    settings: Settings
    kb: KnowledgeBase
    now: datetime
    history: list[dict[str, Any]]  # role and text, oldest first, ending with the new message
    user_id: UUID | None = None
    profile: str | None = None
    chunks: list[Chunk] = field(default_factory=list)  # the parts of kb the model was given
    evidence: list[str] = field(default_factory=list)  # tool results, for the verifier


@dataclass(frozen=True)
class ToolResult:
    data: Any  # JSON sent to the model
    cards: list[dict[str, Any]] = field(default_factory=list)  # shown to the user, not the model


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema
    run: Callable[[Turn, dict[str, Any]], ToolResult]


@dataclass(frozen=True)
class Review:
    """The verifier's decision. A problem means the reply must not be shown as it is."""

    verification: Literal["verified", "unverified", "skipped", "failed"]
    problem: str | None = None


@dataclass(frozen=True)
class TurnResult:
    text: str
    outcome: Literal["answered", "not_in_kb", "safe_reply"]
    verification: Literal["verified", "unverified", "skipped", "failed"]
    sections: list[str]
    cards: list[dict[str, Any]]
