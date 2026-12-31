import json
import time
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fake_gemini import text_reply
from pydantic import SecretStr

from app import worker
from app.feedback import review
from app.routes import dashboard

PASSCODE = "test-passcode"
UNKNOWN = "I don't have that. [NOT IN KB]"


def labels(question_type="fees_and_plans", feeling="neutral", reaction="none"):
    return text_reply(
        json.dumps({"question_type": question_type, "feeling": feeling, "reaction": reaction})
    )


@pytest.fixture
def staff(new_browser, settings, monkeypatch):
    settings.dashboard_passcode = SecretStr(PASSCODE)
    monkeypatch.setattr(dashboard, "get_settings", lambda: settings)
    dashboard._wrong.clear()
    browser = new_browser()
    assert (
        browser.post("/api/dashboard/session", json={"passcode": PASSCODE}).json()["signed_in"]
        is True
    )
    return browser


@pytest.fixture
def person(new_browser, gemini):
    """Sends messages from one browser and returns the reply."""
    browser = new_browser()

    def ask(text, chat, reply="Sure."):
        gemini.replies = [text_reply(reply)] * (2 if "NOT IN KB" in reply else 1)
        body = {"conversation_id": str(chat), "client_message_id": str(uuid4()), "text": text}
        response = browser.post("/api/messages", json=body)
        assert response.status_code == 200
        return response.json()

    ask.browser = browser
    return ask


@pytest.fixture
def run_worker(pool, gateway, gemini, settings):
    def run(*replies):
        gemini.replies = list(replies)
        done = 0
        while worker.run_one(pool, gateway, settings):
            done += 1
        return done

    return run


def rows(pool, sql, *params):
    with pool.connection() as conn:
        return conn.execute(sql, params).fetchall()


def rate(browser, reply, label):
    return browser.put(f"/api/feedback/{reply['id']}", json={"label": label})


def test_rating_can_be_changed_taken_back_and_is_shown_again(person):
    chat = uuid4()
    reply = person("Hi", chat)
    assert reply["feedback"] is None
    for label in ("happy", "unhappy", None):
        assert rate(person.browser, reply, label).json() == {"label": label}
        saved = person.browser.get(f"/api/conversations/{chat}/messages").json()
        assert saved[1]["feedback"] == label


def test_only_the_owner_can_rate_a_reply_and_only_replies(person, new_browser, pool):
    reply = person("Hi", uuid4())
    stranger = new_browser()
    stranger.post("/api/messages", json={"conversation_id": str(uuid4()),
                  "client_message_id": str(uuid4()), "text": "mine"})  # fmt: skip
    assert rate(stranger, reply, "unhappy").status_code == 404
    assert rate(new_browser(), reply, "unhappy").status_code == 404
    assert rate(person.browser, {"id": reply["reply_to"]}, "happy").status_code == 404
    assert rate(person.browser, reply, "angry").status_code == 422
    assert rows(pool, "SELECT * FROM feedback") == []


def test_human_and_ai_labels_are_kept_apart(person, run_worker, pool):
    reply = person("ok whatever", uuid4())
    rate(person.browser, reply, "happy")
    assert run_worker(labels(feeling="unhappy")) == 1
    saved = rows(pool, "SELECT source, label FROM feedback ORDER BY source")
    assert [(r["source"], r["label"]) for r in saved] == [("ai", "unhappy"), ("human", "happy")]


def test_next_message_corrects_the_label_of_the_previous_reply(person, run_worker, pool, gemini):
    chat = uuid4()
    first = person("Fees?", chat, "They are listed.")
    second = person("That's not what I asked", chat)
    run_worker(labels(feeling="neutral"), labels(feeling="unhappy", reaction="unhappy"))
    sent = json.loads(gemini.requests[-1]["input"])
    assert sent["previous_reply"] == "They are listed."
    ai = {r["message_id"]: r["label"] for r in rows(pool, "SELECT * FROM feedback")}
    assert ai == {UUID(first["id"]): "unhappy", UUID(second["id"]): "unhappy"}


def test_late_label_does_not_replace_the_real_reaction(person, run_worker, pool):
    chat = uuid4()
    first = person("Fees?", chat)
    person("Useless", chat)
    first_task, _ = rows(pool, "SELECT id FROM tasks ORDER BY id")
    with pool.connection() as conn:  # the first task fails for a while
        conn.execute("UPDATE tasks SET run_after = now() + interval '1 hour' WHERE id = %s",
                     (first_task["id"],))  # fmt: skip
    run_worker(labels(feeling="unhappy", reaction="unhappy"))
    with pool.connection() as conn:
        conn.execute("UPDATE tasks SET run_after = now()")
    run_worker(labels(feeling="happy"))
    [saved] = rows(pool, "SELECT label FROM feedback WHERE message_id = %s", first["id"])
    assert saved["label"] == "unhappy"


def test_label_cost_counts_towards_the_question(person, run_worker, pool):
    reply = person("Hi", uuid4())
    run_worker(labels())
    [span] = rows(pool, "SELECT * FROM spans WHERE stage = 'turn_analysis'")
    assert str(span["trace_id"]) == reply["reply_to"]
    assert span["cost_usd"] > 0


def test_task_is_retried_then_marked_failed_without_chat_text(person, run_worker, pool):
    person("my secret question", uuid4())
    for attempt in (1, 2, 3):
        assert run_worker(text_reply('{"question_type": "my secret question"}')) == 1
        [task] = rows(pool, "SELECT * FROM tasks")
        assert (task["attempts"], task["last_error"]) == (attempt, "ModelUnavailable")
        assert task["status"] == ("failed" if attempt == 3 else "queued")
        assert run_worker() == 0  # not due yet
        with pool.connection() as conn:
            conn.execute("UPDATE tasks SET run_after = now()")
    assert "secret" not in str(rows(pool, "SELECT * FROM spans"))


def test_daily_cap_does_not_use_up_attempts(person, run_worker, pool, gateway):
    person("Hi", uuid4())
    gateway.daily_cap = 0
    run_worker()
    [task] = rows(pool, "SELECT * FROM tasks")
    assert (task["status"], task["attempts"]) == ("queued", 0)


def test_task_left_running_by_a_crash_is_picked_up(person, run_worker, pool):
    person("Hi", uuid4())
    with pool.connection() as conn:
        conn.execute("UPDATE tasks SET status = 'running'")
    assert run_worker(labels()) == 0
    with pool.connection() as conn:
        conn.execute("UPDATE tasks SET updated_at = now() - interval '6 minutes'")
    assert run_worker(labels()) == 1


def test_worker_thread_starts_wakes_and_stops(person, pool, gateway, gemini, monkeypatch):
    from app.main import app

    monkeypatch.setattr(worker, "PAUSE_S", 0)

    def wait_until_done(count):
        for _ in range(100):
            done = rows(pool, "SELECT 1 FROM tasks WHERE status = 'done'")
            if len(done) == count:
                return True
            time.sleep(0.05)
        return False

    person("left from last time", uuid4())
    gemini.default = lambda request: labels()
    worker.start(app)
    try:
        assert wait_until_done(1)
        person("a new one", uuid4())  # the route wakes the worker
        assert wait_until_done(2)
    finally:
        worker.stop()
    assert not worker._thread.is_alive()


def test_dashboard_needs_the_passcode(new_browser, staff, settings):
    paths = ("overview", "gaps", "conversations", f"conversations/{uuid4()}", "health", "review")
    for path in paths:
        assert new_browser().get(f"/api/dashboard/{path}").status_code == 401
    close = new_browser().post(f"/api/dashboard/review/{uuid4()}", json={"cause": "wrong_answer"})
    assert close.status_code == 401
    assert staff.get("/api/dashboard/overview").status_code == 200

    forged = new_browser()
    future = int(time.time()) + 999
    for value in (f"{future}.{'0' * 64}", "", ".", "x.y", f"{future}."):
        forged.cookies.set(dashboard.COOKIE, value)
        assert forged.get("/api/dashboard/overview").status_code == 401
    expired = str(int(time.time()) - 1)
    forged.cookies.set(dashboard.COOKIE, f"{expired}.{dashboard._signature(PASSCODE, expired)}")
    assert forged.get("/api/dashboard/overview").status_code == 401

    settings.dashboard_passcode = SecretStr("changed")
    assert staff.get("/api/dashboard/overview").status_code == 401
    settings.dashboard_passcode = SecretStr("")  # not set up: nobody gets in
    assert staff.get("/api/dashboard/overview").status_code == 401


def test_guessing_the_passcode_is_limited(staff, new_browser):
    guesser = new_browser()
    codes = [
        guesser.post("/api/dashboard/session", json={"passcode": f"guess {i}"}).status_code
        for i in range(dashboard.WRONG_LIMIT + 1)
    ]
    assert codes == [401] * dashboard.WRONG_LIMIT + [429]


def test_overview_matches_the_tables(person, staff, run_worker, pool, gemini):
    chat = uuid4()
    first = person("Fees?", chat)
    person("And the refund policy?", chat, UNKNOWN)
    person("Hello", uuid4())
    rate(person.browser, first, "happy")
    run_worker(labels(feeling="neutral"), labels(), labels("other", "happy"))
    with pool.connection() as conn:  # eval traffic must not count
        conn.execute(
            """INSERT INTO spans (trace_id, environment, stage, cost_usd, latency_ms, status)
               VALUES (gen_random_uuid(), 'eval', 'agent', 99, 1, 'ok')"""
        )
    seen = staff.get("/api/dashboard/overview").json()
    [real] = rows(
        pool,
        """SELECT sum(cost_usd)::float8 AS cost, sum(input_tokens)::int AS input, count(*)::int AS n
           FROM spans WHERE environment <> 'eval'""",
    )
    assert (seen["questions"], seen["chats"]) == (3, 2)
    assert seen["usage"]["cost_usd"] == pytest.approx(real["cost"])
    assert (seen["usage"]["input_tokens"], seen["usage"]["calls"]) == (real["input"], real["n"])
    assert sum(s["cost_usd"] for s in seen["usage"]["stages"]) == pytest.approx(real["cost"])
    assert sum(d["questions"] for d in seen["daily"]) == 3
    assert seen["question_types"] == [
        {"name": "fees_and_plans", "count": 2},
        {"name": "other", "count": 1},
    ]
    assert seen["sentiment"] == {
        "human": {"happy": 1, "neutral": 0, "unhappy": 0},
        "ai": {"happy": 1, "neutral": 2, "unhappy": 0},
    }
    assert seen["agreement"] == {"rated_by_both": 1, "same": 0}


def test_gaps_conversations_and_health(person, staff, run_worker):
    chat = uuid4()
    person("Is there a refund?", chat, UNKNOWN)
    reply = person("Hostel available?", chat, UNKNOWN)
    rate(person.browser, reply, "unhappy")
    run_worker(labels(), labels())
    [gap] = staff.get("/api/dashboard/gaps").json()
    assert (gap["question_type"], gap["count"]) == ("fees_and_plans", 2)
    assert gap["questions"] == ["Hostel available?", "Is there a refund?"]

    [listed] = staff.get("/api/dashboard/conversations").json()
    assert (listed["questions"], listed["unhappy"]) == (2, 1)
    opened = staff.get(f"/api/dashboard/conversations/{chat}").json()
    assert (opened[3]["feedback"], opened[3]["ai_feeling"]) == ("unhappy", "neutral")
    assert listed["cost_usd"] == pytest.approx(
        sum(m["usage"]["cost_usd"] for m in opened if m["usage"])
    )
    assert staff.get(f"/api/dashboard/conversations/{uuid4()}").status_code == 404

    health = staff.get("/api/dashboard/health").json()
    assert health["tasks"] == {"done": 2}
    assert health["median_ms"] is not None
    assert health["replies"] == [{"outcome": "not_in_kb", "verification": "unverified", "count": 2}]


def test_review_queue_closes_and_reopens(person, staff, run_worker, monkeypatch):
    chat = uuid4()
    fine = person("Fees?", chat)
    unknown = person("Refund?", chat, UNKNOWN)
    unhappy = person("Dates?", chat)
    rate(person.browser, fine, "happy")
    rate(person.browser, unhappy, "unhappy")
    # The AI thinks the first one went badly, but the person said they were happy.
    run_worker(labels(feeling="unhappy"), labels(), labels())

    def queue():
        return [item["message_id"] for item in staff.get("/api/dashboard/review").json()]

    assert set(queue()) == {unhappy["id"], unknown["id"]}
    monkeypatch.setattr(review, "urgency", lambda item: item.outcome == "not_in_kb")
    assert queue() == [unknown["id"], unhappy["id"]]

    url = f"/api/dashboard/review/{unhappy['id']}"
    assert staff.post(url, json={"cause": "bored"}).status_code == 422
    assert staff.post(url, json={"cause": "wrong_answer", "note": "Fixed"}).status_code == 200
    assert queue() == [unknown["id"]]
    rate(person.browser, unhappy, "unhappy")
    assert set(queue()) == {unhappy["id"], unknown["id"]}


def test_empty_dashboard_works(staff):
    for path in ("overview", "gaps", "conversations", "health", "review"):
        assert staff.get(f"/api/dashboard/{path}").status_code == 200


def test_possible_wrong_answers_are_reviewed_before_missing_facts():
    def item(outcome, human=None, ai=None, similar_gaps=0):
        return review.ReviewItem(uuid4(), uuid4(), "q", "r", outcome, human, ai, None,
                                 similar_gaps, datetime.now(UTC))  # fmt: skip

    worst_first = [
        item("answered", human="unhappy", ai="happy"),
        item("answered", ai="unhappy"),
        item("not_in_kb", human="unhappy", similar_gaps=2),
        item("not_in_kb", ai="neutral", similar_gaps=500),
        item("not_in_kb", human="happy", ai="unhappy", similar_gaps=10),
        item("not_in_kb", similar_gaps=1),
        item("safe_reply", similar_gaps=50),  # that count is about other replies
    ]
    scores = [review.urgency(i) for i in worst_first]
    assert scores == sorted(set(scores), reverse=True)
