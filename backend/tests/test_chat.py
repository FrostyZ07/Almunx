import threading
from uuid import uuid4

import pytest
from fake_gemini import text_reply


def message(text="Hi", conversation_id=None, client_message_id=None):
    return {
        "conversation_id": str(conversation_id or uuid4()),
        "client_message_id": str(client_message_id or uuid4()),
        "text": text,
    }


def test_history_survives_and_context_is_sent(new_browser, gemini):
    browser, chat = new_browser(), uuid4()
    gemini.replies = [text_reply("It costs ₹20,060. [KB 3.1]"), text_reply("₹25,000. [KB 3.1]")]
    first = browser.post("/api/messages", json=message("AI FDE Accelerator plans?", chat)).json()
    browser.post("/api/messages", json=message("And the other plan?", chat))
    assert first["sections"] == [{"id": "3.1", "title": "AI FDE Accelerator"}]
    assert [s["content"][0]["text"] for s in gemini.requests[1]["input"]] == [
        "AI FDE Accelerator plans?",
        "It costs ₹20,060.",
        "And the other plan?",
    ]

    reopened = new_browser()
    reopened.cookies = browser.cookies
    [listed] = reopened.get("/api/conversations").json()
    assert (listed["title"], listed["last_message"]) == ("AI FDE Accelerator plans?", "₹25,000.")
    saved = reopened.get(f"/api/conversations/{chat}/messages").json()
    assert [m["role"] for m in saved] == ["user", "assistant", "user", "assistant"]


def test_another_user_cannot_read_or_write_a_chat(new_browser, gemini):
    owner, stranger, chat = new_browser(), new_browser(), uuid4()
    owner.post("/api/messages", json=message("private", chat))
    stranger.post("/api/messages", json=message("my own chat"))
    for person in (stranger, new_browser()):
        assert str(chat) not in person.get("/api/conversations").text
        assert person.get(f"/api/conversations/{chat}/messages").status_code == 404
        assert person.get(f"/api/conversations/{chat}/usage").status_code == 404
        assert person.post("/api/messages", json=message("let me in", chat)).status_code == 404
    assert len(gemini.requests) == 2


def test_costs_add_up_from_calls_to_query_to_conversation(new_browser, gemini, pool):
    browser, chat = new_browser(), uuid4()
    gemini.replies = [503]  # a failed attempt must be counted too
    replies = [browser.post("/api/messages", json=message("Hi", chat)).json() for _ in range(3)]
    total = browser.get(f"/api/conversations/{chat}/usage").json()
    with pool.connection() as conn:
        spans = conn.execute(
            # Preparing the Knowledge Base belongs to no one's question.
            """SELECT count(*)::int AS calls, sum(cost_usd)::float8 AS cost FROM spans
               WHERE stage <> 'kb_index'"""
        ).fetchone()
    assert (
        spans["calls"] == total["calls"] == sum(r["usage"]["calls"] for r in replies) == 10
    )  # 3 searches, 3 answers, 3 checks, 1 failure
    assert spans["cost"] == pytest.approx(total["cost_usd"])
    assert spans["cost"] == pytest.approx(sum(r["usage"]["cost_usd"] for r in replies))
    for usage in (total, *(r["usage"] for r in replies)):
        assert usage["cost_usd"] == pytest.approx(sum(s["cost_usd"] for s in usage["stages"]))


def test_repeating_a_message_gives_the_same_reply(new_browser, gemini):
    browser, body = new_browser(), message()
    first = browser.post("/api/messages", json=body).json()
    assert browser.post("/api/messages", json=body).json() == first
    assert len(gemini.requests) == 1


def test_failed_turn_can_be_retried(new_browser, gemini):
    browser, body = new_browser(), message()
    gemini.replies = [503, 503]
    failed = browser.post("/api/messages", json=body)
    assert (failed.status_code, "try again" in failed.json()["detail"]) == (503, True)
    assert browser.post("/api/messages", json=body).status_code == 200
    saved = browser.get(f"/api/conversations/{body['conversation_id']}/messages").json()
    assert [m["role"] for m in saved] == ["user", "assistant"]


def test_one_turn_at_a_time_per_chat(new_browser, gemini):
    browser, chat = new_browser(), uuid4()
    browser.post("/api/messages", json=message("first", chat))
    started, release = threading.Event(), threading.Event()

    def slow(request):
        started.set()
        release.wait(10)
        return text_reply("done")

    gemini.default = slow
    codes = []
    slow_turn = threading.Thread(
        target=lambda: codes.append(
            browser.post("/api/messages", json=message("slow", chat)).status_code
        )
    )
    slow_turn.start()
    assert started.wait(10)
    second = browser.post("/api/messages", json=message("impatient", chat))
    release.set()
    slow_turn.join()
    assert (codes, second.status_code) == ([200], 409)


def test_message_limits(new_browser, settings):
    browser = new_browser()
    assert browser.post("/api/messages", json=message("   ")).status_code == 422
    assert browser.post("/api/messages", json=message("x" * 2001)).status_code == 422
    settings.user_messages_per_minute = 1
    assert browser.post("/api/messages", json=message()).status_code == 200
    assert browser.post("/api/messages", json=message()).status_code == 429


def test_cookie_is_protected_and_not_stored(new_browser, settings, pool):
    settings.environment = "production"
    response = new_browser().post("/api/messages", json=message())
    cookie = response.headers["set-cookie"]
    assert all(flag in cookie for flag in ("HttpOnly", "Secure", "SameSite=lax"))
    token = cookie.split("=", 1)[1].split(";")[0]
    with pool.connection() as conn:
        assert conn.execute("SELECT token_hash FROM users").fetchone()["token_hash"] != token


def test_reading_does_not_create_users(new_browser, pool):
    assert new_browser().get("/api/conversations").json() == []
    with pool.connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == 0
