from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fake_gemini import text_reply, tool_reply

from app.agent import verifier
from app.agent.kb import Chunk, load_kb
from app.agent.loop import SAFE_REPLY, run_turn
from app.agent.prompt import split_tags, system_prompt
from app.agent.types import Review, Tool, ToolResult, Turn
from app.llm.gateway import ModelUnavailable, Trace

NOW = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)  # already 31 December in India


@pytest.fixture
def turn(gateway, settings):
    return Turn(
        trace=Trace(trace_id=uuid4(), environment="local"),
        gateway=gateway,
        settings=settings,
        kb=load_kb(),
        now=NOW,
        history=[{"role": "user", "text": "What does it cost?"}],
    )


def make_tool(run):
    return Tool("find", "Finds things.", {"type": "object", "properties": {}}, run)


def test_kb_snapshot_is_whole():
    kb = load_kb()
    assert kb.sections["3.1"] == "AI FDE Accelerator"
    assert list(kb.sections)[-1] == "6"
    for fact in ("₹20,060", "₹25,000", "₹1,25,000", "18 Jan to 26 Feb 2027", "+91 99490 14298"):
        assert fact in kb.text
    assert "base64" not in kb.text


def test_prompt_has_the_indian_date_and_labelled_chunks():
    prompt = system_prompt([Chunk("3.1", "Programs > Plans", "FACTS")], NOW)
    assert "Today is Thursday, 31 December 2026, in India." in prompt
    assert prompt.endswith("<knowledge_base>\n[KB 3.1] Programs > Plans\nFACTS\n</knowledge_base>")


def test_tags_are_removed_and_sections_not_given_are_dropped():
    draft = "It costs ₹20,060 [KB 3.1].\n\nAnd more. [KB 3.1] [KB 9.9]"
    assert split_tags(draft, {"3.1", "6"}) == ("It costs ₹20,060.\n\nAnd more.", ["3.1"], False)
    assert split_tags("I don't know. [NOT IN KB]", set()) == ("I don't know.", [], True)


def test_tool_result_goes_back_to_the_model(turn, gemini):
    gemini.replies = [tool_reply("find", {"q": "ai"}), text_reply("Found one.")]
    result = run_turn(turn, [make_tool(lambda t, args: ToolResult({"got": args}, [{"id": 7}]))])
    assert (result.text, result.cards) == ("Found one.", [{"id": 7}])
    sent = gemini.requests[1]["input"]
    assert [step["type"] for step in sent] == [
        "user_input",
        "thought",
        "function_call",
        "function_result",
    ]
    assert sent[1]["signature"] == "c2lnbmF0dXJl"
    assert turn.evidence == ['{"got": {"q": "ai"}}']


def test_broken_tool_does_not_break_the_chat(turn, gemini):
    def broken(turn, args):
        raise RuntimeError("https://private-link")

    gemini.replies = [tool_reply("find", {}), text_reply("The jobs portal isn't working.")]
    assert run_turn(turn, [make_tool(broken)]).cards == []
    assert gemini.requests[1]["input"][-1]["is_error"] is True
    assert "private-link" not in str(gemini.requests[1])


def test_tool_loop_ends(turn, gemini):
    gemini.default = lambda request: tool_reply("find", {})
    with pytest.raises(ModelUnavailable):
        run_turn(turn, [make_tool(lambda t, args: ToolResult({}))])
    assert len(gemini.requests) == 4
    assert not gemini.requests[3].get("tools")


def test_problem_reply_is_rewritten_once(turn, gemini, monkeypatch):
    reviews = [Review("failed", "The fee is wrong."), Review("verified")]
    monkeypatch.setattr(verifier, "review", lambda turn, draft: reviews.pop(0))
    gemini.replies = [text_reply("It costs ₹1."), text_reply("It costs ₹20,060. [KB 3.1]")]
    result = run_turn(turn, [])
    assert (result.text, result.verification) == ("It costs ₹20,060.", "verified")
    assert "The fee is wrong." in str(gemini.requests[1]["input"][-1])


def test_second_problem_gives_the_safe_reply(turn, gemini, monkeypatch):
    monkeypatch.setattr(verifier, "review", lambda turn, draft: Review("failed", "Wrong."))
    result = run_turn(turn, [])
    assert (result.text, result.outcome) == (SAFE_REPLY, "safe_reply")
    assert len(gemini.requests) == 2
