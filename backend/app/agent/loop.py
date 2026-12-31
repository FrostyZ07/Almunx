import json
import logging
from typing import Any

from app.agent import verifier
from app.agent.prompt import NOT_IN_KB_TAG, history_steps, split_tags, system_prompt
from app.agent.retrieval import CHUNKS, search, search_text
from app.agent.types import Tool, Turn, TurnResult
from app.jobs.tools import TOOLS
from app.llm.gateway import ModelUnavailable

log = logging.getLogger(__name__)

MAX_TOOL_STEPS = 3
MAX_DRAFTS = 2  # the first answer plus one rewrite

SAFE_REPLY = (
    "I'm not sure enough about that to give you an answer. Please check with the Alumnx team on "
    "WhatsApp at +91 99490 14298 or at support@alumnx.com."
)


def run_turn(turn: Turn, tools: list[Tool] = TOOLS) -> TurnResult:
    """Answer the last message in turn.history. Raises ModelUnavailable if Gemini can't be used."""
    found = search(turn.gateway, turn.trace, turn.settings, turn.kb, search_text(turn.history))
    turn.chunks = found[:CHUNKS]
    steps = history_steps(turn.history)
    cards: list[dict[str, Any]] = []

    for draft_number in range(MAX_DRAFTS):
        draft = _write_draft(turn, steps, tools, cards)
        if draft_number == 0 and NOT_IN_KB_TAG in draft and not turn.evidence:
            # The search may have missed it, so look at more chunks before saying we don't know.
            turn.chunks = found
            steps = history_steps(turn.history)
            draft = _write_draft(turn, steps, tools, cards)
        review = verifier.review(turn, draft)
        if review.problem is None:
            text, sections, not_in_kb = split_tags(draft, {chunk.section for chunk in turn.chunks})
            if not text:
                raise ModelUnavailable("empty reply")
            outcome = "not_in_kb" if not_in_kb else "answered"
            return TurnResult(text, outcome, review.verification, sections, cards)
        steps += history_steps(
            [
                {
                    "role": "user",
                    "text": "[Automatic check, not from the user] Your last reply was not sent. "
                    f"Problem: {review.problem} Write the reply again without it, using only the "
                    "Knowledge Base and tool results.",
                }
            ]
        )
    return TurnResult(SAFE_REPLY, "safe_reply", "failed", [], [])


def _write_draft(
    turn: Turn,
    steps: list[dict[str, Any]],
    tools: list[Tool],
    cards: list[dict[str, Any]],
) -> str:
    """Let the model use tools, then return its text. Adds to steps and cards as it goes."""
    system = system_prompt(turn.chunks, turn.now, turn.profile)
    by_name = {tool.name: tool for tool in tools}
    declared = [
        {"name": t.name, "description": t.description, "parameters": t.parameters} for t in tools
    ]
    for step_number in range(MAX_TOOL_STEPS + 1):
        may_use_tools = step_number < MAX_TOOL_STEPS
        reply = turn.gateway.generate(
            turn.trace,
            "agent",
            model=turn.settings.model_agent,
            system=system,
            input=steps,
            tools=declared if may_use_tools else None,
        )
        steps += reply.steps
        if not reply.tool_calls:
            return reply.text
        for call in reply.tool_calls:
            result, failed = _run_tool(turn, by_name.get(call.name), call.arguments, cards)
            turn.evidence.append(result)
            steps.append(
                {
                    "type": "function_result",
                    "call_id": call.id,
                    "name": call.name,
                    "result": result,
                    "is_error": failed,
                }
            )
    raise ModelUnavailable("too many tool steps")


def _run_tool(
    turn: Turn, tool: Tool | None, arguments: dict[str, Any], cards: list[dict[str, Any]]
) -> tuple[str, bool]:
    if tool is None:
        return "There is no such tool.", True
    try:
        result = tool.run(turn, arguments)
    except ModelUnavailable:
        raise
    except Exception as error:  # noqa: BLE001 - any tool failure becomes an honest reply
        # Type only: the message could contain the private MCP link or resume text.
        log.error("Tool %s failed: %s", tool.name, type(error).__name__)
        return "This tool isn't working right now. Tell the person, and don't invent results.", True
    cards.extend(result.cards)
    return json.dumps(result.data, ensure_ascii=False), False
