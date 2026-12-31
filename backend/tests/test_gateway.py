from decimal import Decimal
from uuid import uuid4

import pytest
from fake_gemini import text_reply

from app.llm.gateway import DailyCapReached, ModelUnavailable, Trace
from app.llm.prices import Usage, cost_usd

LITE = "gemini-3.5-flash-lite"


def call(gateway, trace=None, model=LITE):
    trace = trace or Trace(trace_id=uuid4(), environment="local")
    return gateway.generate(trace, "agent", model=model, system="s", input="hi")


def spans(pool):
    with pool.connection() as conn:
        return conn.execute("SELECT * FROM spans ORDER BY id").fetchall()


def test_thinking_is_billed_as_output_and_cached_input_is_cheaper():
    price = {
        "input_usd": Decimal("0.30"),
        "cached_usd": Decimal("0.03"),
        "output_usd": Decimal("2.50"),
    }
    usage = Usage(input=9000, cached=8000, output=100, thinking=50)
    # 1,000 x 0.30 + 8,000 x 0.03 + 150 x 2.50, per million
    assert cost_usd(usage, price) == Decimal("0.000915")


def test_prices_follow_their_start_date(pool):
    query = """SELECT input_usd FROM model_prices WHERE model = 'gemini-3.8-flash'
               AND effective_from <= %s::timestamptz ORDER BY effective_from DESC LIMIT 1"""
    with pool.connection() as conn:
        assert conn.execute(query, ("2026-12-31T23:59Z",)).fetchone()["input_usd"] == Decimal(
            "0.75"
        )
        assert conn.execute(query, ("2027-01-01T00:00Z",)).fetchone()["input_usd"] == Decimal(
            "1.50"
        )


def test_call_is_recorded_and_not_stored_by_google(gateway, gemini, pool):
    assert call(gateway).text == "Hello! How can I help?"
    assert gemini.requests[0]["store"] is False
    [span] = spans(pool)
    assert (span["input_tokens"], span["cached_tokens"]) == (9000, 8000)
    assert (span["output_tokens"], span["thinking_tokens"]) == (100, 50)
    assert span["cost_usd"] == Decimal("0.000915")
    assert span["status"] == "ok"


def test_failed_attempt_is_recorded_then_retried(gateway, gemini, pool):
    gemini.replies = [503, text_reply("fine")]
    assert call(gateway).text == "fine"
    assert [(s["attempt"], s["status"]) for s in spans(pool)] == [(1, "error"), (2, "ok")]


def test_gives_up_after_two_attempts(gateway, gemini):
    gemini.replies = [429, 429, text_reply("too late")]
    with pytest.raises(ModelUnavailable):
        call(gateway)
    assert len(gemini.requests) == 2


def test_permanent_error_is_not_retried(gateway, gemini):
    gemini.replies = [400]
    with pytest.raises(ModelUnavailable):
        call(gateway)
    assert len(gemini.requests) == 1


def test_cut_off_reply_is_not_used(gateway, gemini):
    gemini.replies = [{**text_reply("The fee is ₹20,"), "status": "incomplete"}]
    with pytest.raises(ModelUnavailable):
        call(gateway)


def test_daily_cap_stops_calls_but_ignores_evals(gateway, gemini):
    gateway.daily_cap = 1
    call(gateway, Trace(trace_id=uuid4(), environment="eval"))
    call(gateway)
    with pytest.raises(DailyCapReached):
        call(gateway)
    assert len(gemini.requests) == 2


def test_tool_failure_hides_the_message(gateway, pool):
    trace = Trace(trace_id=uuid4(), environment="local")
    with pytest.raises(RuntimeError), gateway.tool_span(trace, "job_search"):
        raise RuntimeError("could not reach https://private-link")
    [span] = spans(pool)
    assert (span["status"], span["error"], span["model"]) == ("error", "RuntimeError", None)
