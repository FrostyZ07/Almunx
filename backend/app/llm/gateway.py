"""The only way to reach Gemini or an outside tool. Every attempt becomes one row in spans."""

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx2 as httpx
from google import genai
from google.genai import errors, types
from google.genai._interactions import APIConnectionError, APIError
from psycopg_pool import ConnectionPool

from app.llm.prices import Usage, cost_usd

log = logging.getLogger(__name__)

ATTEMPTS = 2
RETRY_DELAY_S = 1.5
CALL_TIMEOUT_S = 30.0
EMBEDDING_SIZE = 768  # must match kb_embeddings
RETRY_STATUSES = {429, 500, 502, 503, 504}
NO_USAGE = Usage()
PACIFIC = ZoneInfo("America/Los_Angeles")


class ModelUnavailable(Exception):
    """No usable answer from the model. The user should be asked to try again."""


class DailyCapReached(ModelUnavailable):
    """Our own daily cap was hit, so no call was made."""


@dataclass
class Trace:
    """Identifies the work that a group of calls belongs to. For chat, trace_id is the user message."""

    trace_id: UUID
    environment: str
    conversation_id: UUID | None = None
    release_id: int | None = None
    deadline: float = field(default_factory=lambda: time.monotonic() + 90)

    def seconds_left(self) -> float:
        return self.deadline - time.monotonic()


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ModelReply:
    text: str
    tool_calls: list[ToolCall]
    steps: list[dict[str, Any]]  # send these back unchanged when continuing after a tool call


def create_client(api_key: str) -> genai.Client:
    # The SDK's hidden retries are off: each attempt must be recorded, so the gateway retries itself.
    options = types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1))
    return genai.Client(api_key=api_key, http_options=options)


class Gateway:
    def __init__(self, client: Any, pool: ConnectionPool, daily_cap: int):
        self.client = client
        self.pool = pool
        self.daily_cap = daily_cap

    def generate(
        self,
        trace: Trace,
        stage: str,
        *,
        model: str,
        system: str,
        input: str | list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        schema: dict[str, Any] | None = None,
        thinking: str | None = None,
        max_output_tokens: int = 2048,
    ) -> ModelReply:
        """Call Gemini, retrying once on a temporary failure. Raises ModelUnavailable."""
        request: dict[str, Any] = {
            "model": model,
            "system_instruction": system,
            "input": input,
            "store": False,
            "generation_config": {"max_output_tokens": max_output_tokens},
        }
        if thinking:
            request["generation_config"]["thinking_level"] = thinking
        if tools:
            request["tools"] = [{"type": "function", **tool} for tool in tools]
        if schema:
            request["response_format"] = {
                "type": "text",
                "mime_type": "application/json",
                "schema": schema,
            }

        def call(timeout_s: float) -> tuple[Any, Usage, str | None]:
            result = self.client.interactions.create(**request, timeout=timeout_s)
            finished = result.status in ("completed", "requires_action")
            return result, _usage(result), None if finished else f"status {result.status}"

        return _reply(self._attempt(trace, stage, model, call))

    def embed(self, trace: Trace, stage: str, *, model: str, texts: list[str]) -> list[list[float]]:
        """One vector per text, in order. Raises ModelUnavailable."""
        # Each text needs its own Content: a plain list gives one merged vector for all of them.
        contents = [types.Content(parts=[types.Part(text=text)]) for text in texts]

        def call(timeout_s: float) -> tuple[Any, Usage, str | None]:
            result = self.client.models.embed_content(
                model=model,
                contents=contents,
                config=types.EmbedContentConfig(
                    output_dimensionality=EMBEDDING_SIZE,
                    http_options=types.HttpOptions(timeout=round(timeout_s * 1000)),
                ),
            )
            vectors = [e.values or [] for e in result.embeddings or []]
            usable = [len(v) for v in vectors] == [EMBEDDING_SIZE] * len(texts)
            tokens = result.usage_metadata.prompt_token_count if result.usage_metadata else None
            if tokens is None:
                log.warning("No token count for %s, so its cost is recorded as 0", model)
            return vectors, Usage(input=tokens or 0), None if usable else "wrong embeddings"

        return self._attempt(trace, stage, model, call)

    def _attempt(
        self,
        trace: Trace,
        stage: str,
        model: str,
        call: Callable[[float], tuple[Any, Usage, str | None]],
    ) -> Any:
        """Run call(timeout_s) -> (result, usage, problem), recording and retrying as needed."""
        for attempt in range(1, ATTEMPTS + 1):
            self._check_daily_cap(model, trace.environment)
            if trace.seconds_left() < 1:
                raise ModelUnavailable("out of time")
            started = time.monotonic()
            try:
                result, usage, problem = call(min(CALL_TIMEOUT_S, trace.seconds_left()))
            except (APIError, errors.APIError, httpx.TransportError) as error:
                status = getattr(error, "status_code", None) or getattr(error, "code", None)
                name = f"{type(error).__name__} {status or ''}".strip()
                self._record(trace, stage, model, attempt, started, error=name)
                log.warning("Gemini call failed: stage=%s %s: %s", stage, name, error)
                no_answer = isinstance(error, (APIConnectionError, httpx.TransportError))
                temporary = no_answer or status in RETRY_STATUSES
                if temporary and attempt < ATTEMPTS and trace.seconds_left() > RETRY_DELAY_S + 1:
                    time.sleep(RETRY_DELAY_S)
                    continue
                raise ModelUnavailable(name) from error

            self._record(trace, stage, model, attempt, started, usage, error=problem)
            if problem:
                raise ModelUnavailable(problem)
            return result
        raise AssertionError("unreachable")

    @contextmanager
    def tool_span(self, trace: Trace, stage: str) -> Iterator[None]:
        """Record a non-model call, such as a jobs portal search."""
        started = time.monotonic()
        try:
            yield
        except Exception as error:
            # Only the type: the message could contain the private MCP link.
            self._record(trace, stage, None, 1, started, error=type(error).__name__)
            raise
        self._record(trace, stage, None, 1, started)

    def _check_daily_cap(self, model: str, environment: str) -> None:
        # Google's daily quota resets at midnight Pacific time. Evals use another project's quota.
        midnight = datetime.now(PACIFIC).replace(hour=0, minute=0, second=0, microsecond=0)
        with self.pool.connection() as conn:
            row = conn.execute(
                """SELECT count(*) AS calls FROM spans
                   WHERE model = %s AND (environment = 'eval') = %s
                     AND created_at >= %s""",
                (model, environment == "eval", midnight),
            ).fetchone()
        if row["calls"] >= self.daily_cap:
            raise DailyCapReached(model)

    def _record(
        self,
        trace: Trace,
        stage: str,
        model: str | None,
        attempt: int,
        started: float,
        usage: Usage = NO_USAGE,
        error: str | None = None,
    ) -> None:
        latency_ms = round((time.monotonic() - started) * 1000)
        with self.pool.connection() as conn:
            cost = Decimal(0)
            if model:
                price = conn.execute(
                    """SELECT input_usd, cached_usd, output_usd FROM model_prices
                       WHERE model = %s AND effective_from <= now()
                       ORDER BY effective_from DESC LIMIT 1""",
                    (model,),
                ).fetchone()
                if price:
                    cost = cost_usd(usage, price)
                else:
                    log.error("No price for model %s, so its cost is recorded as 0", model)
            conn.execute(
                """INSERT INTO spans (trace_id, conversation_id, release_id, environment, stage,
                       model, attempt, input_tokens, cached_tokens, output_tokens, thinking_tokens,
                       cost_usd, latency_ms, status, error)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    trace.trace_id, trace.conversation_id, trace.release_id, trace.environment,
                    stage, model, attempt, usage.input, usage.cached, usage.output, usage.thinking,
                    cost, latency_ms, "error" if error else "ok", error,
                ),
            )  # fmt: skip


def _usage(result: Any) -> Usage:
    usage = result.usage
    if usage is None:
        return Usage()
    return Usage(
        input=(usage.total_input_tokens or 0) + (usage.total_tool_use_tokens or 0),
        cached=usage.total_cached_tokens or 0,
        output=usage.total_output_tokens or 0,
        thinking=usage.total_thought_tokens or 0,
    )


def _reply(result: Any) -> ModelReply:
    steps = result.steps or []
    calls = [ToolCall(s.id, s.name, s.arguments) for s in steps if s.type == "function_call"]
    return ModelReply(
        text=(result.output_text or "").strip(),
        tool_calls=calls,
        steps=[step.model_dump(mode="json", by_alias=True, exclude_none=True) for step in steps],
    )
