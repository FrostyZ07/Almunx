from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fake_gemini import text_reply, tool_reply

from app.agent.checks import find_problem
from app.agent.kb import Chunk, load_kb
from app.agent.loop import SAFE_REPLY, run_turn
from app.agent.types import Tool, ToolResult, Turn
from app.llm.gateway import Trace

PLANS = next(c for c in load_kb().chunks if c.path.endswith("The two plans"))
CONTACT = next(c for c in load_kb().chunks if c.path.endswith("Contact"))


@pytest.fixture
def turn(gateway, settings):
    trace = Trace(trace_id=uuid4(), environment="local")
    history = [{"role": "user", "text": "Is the fee ₹9,999?"}]
    now = datetime(2026, 12, 31, tzinfo=UTC)
    return Turn(trace, gateway, settings, load_kb(), now, history, chunks=[PLANS, CONTACT])


@pytest.mark.parametrize(
    "draft",
    [
        "It's **₹25,000** incl. GST. [KB 3.1]",
        "₹ 25000 including GST",
        "It isn't ₹9,999, it's ₹20,060.",  # the person's own number may be corrected
        "फीस ₹२५,००० है।",
        "Call +91 99490 14298, or write to support@alumnx.com. See https://www.alumnx.com/.",
        "Today is 31 December 2026. Classes are 5 days a week, 9 to 10 PM.",
        "I don't have that information. [NOT IN KB]",
    ],
)
def test_supported_numbers_and_links_pass(turn, draft):
    assert find_problem(turn, draft) is None


@pytest.mark.parametrize(
    ("draft", "named"),
    [
        ("It's ₹24,999. [KB 3.1]", "24999"),
        ("It's ₹2,500.", "2500"),
        ("You save 40%.", "40"),
        ("Apply at https://alumnx.com/apply-now.", "apply-now"),
        ("Write to fees@alumnx.com", "fees@alumnx.com"),
        ("See alumnx-courses.in", "alumnx-courses.in"),
        ("It's ₹25,000. [KB 9.9]", "sections"),
    ],
)
def test_invented_numbers_links_and_sections_are_named(turn, draft, named):
    assert named in find_problem(turn, draft)


def test_numbers_from_tools_count_as_evidence(turn):
    draft = "Job 4471 pays 18 LPA."
    assert find_problem(turn, draft)
    turn.evidence.append('{"id": 4471, "pay": "18 LPA"}')
    assert find_problem(turn, draft) is None


def test_invented_fee_is_rewritten_without_paying_for_a_model_check(turn, gemini):
    gemini.replies = [text_reply("It's ₹24,999."), text_reply("Plans are listed on our site.")]
    result = run_turn(turn, [])
    assert (result.text, result.verification) == ("Plans are listed on our site.", "verified")
    assert "24999" in str(gemini.requests[1]["input"][-1])
    assert len(gemini.checked) == 1


def test_model_check_sees_the_evidence_and_can_block(turn, gemini):
    gemini.verdicts = ["Mock interviews are only in the other plan.", "Still wrong."]
    result = run_turn(turn, [])
    assert (result.text, result.outcome, result.verification) == (
        SAFE_REPLY, "safe_reply", "failed",
    )  # fmt: skip
    seen = gemini.checked[0]
    assert len(seen["knowledge_base_sections"]) == 5
    assert (seen["reply"], seen["conversation"][-1]["text"]) == (
        "Hello! How can I help?", "Is the fee ₹9,999?",
    )  # fmt: skip
    assert "31 December 2026" in seen["today"]


def test_tool_results_reach_the_model_check(turn, gemini):
    gemini.replies = [tool_reply("find", {}), text_reply("I found a job.")]
    tool = Tool("find", "Finds.", {"type": "object", "properties": {}},
                lambda turn, args: ToolResult([{"title": "AI Engineer"}]))  # fmt: skip
    run_turn(turn, [tool])
    assert "AI Engineer" in gemini.checked[0]["tool_results"][0]


def test_broken_checker_does_not_stop_the_reply(turn, gemini):
    gemini.verdicts = [500, 500]
    assert run_turn(turn, []).verification == "unverified"


def test_checker_can_be_switched_off_for_evals(turn, gemini, settings):
    settings.verify_replies = False
    gemini.replies = [text_reply("It's ₹24,999.")]
    assert run_turn(turn, []).verification == "unverified"
    assert gemini.checked == []


def test_safe_reply_would_pass_its_own_check(turn):
    turn.chunks = [Chunk("1", "Overview", "Nothing useful")]
    assert find_problem(turn, SAFE_REPLY) is None
