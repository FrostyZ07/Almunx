from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fake_gemini import text_reply, tool_reply

from app.agent.kb import KnowledgeBase, load_kb
from app.agent.loop import run_turn
from app.agent.retrieval import CHUNKS, MORE_CHUNKS, search, search_text
from app.agent.types import Tool, ToolResult, Turn
from app.llm.gateway import ModelUnavailable, Trace


@pytest.fixture
def find(gateway, settings):
    def find(text, kb=None):
        trace = Trace(trace_id=uuid4(), environment="local")
        return search(gateway, trace, settings, kb or load_kb(), text)

    return find


@pytest.fixture
def ask(gateway, settings):
    def ask(*texts, tools=()):
        history = [
            {"role": "assistant" if i % 2 else "user", "text": text} for i, text in enumerate(texts)
        ]
        trace = Trace(trace_id=uuid4(), environment="local")
        turn = Turn(trace, gateway, settings, load_kb(), datetime.now(UTC), history)
        return run_turn(turn, list(tools)), turn

    return ask


def stages(pool):
    with pool.connection() as conn:
        return conn.execute("SELECT * FROM spans ORDER BY id").fetchall()


def chunk(path_end):
    [found] = [c for c in load_kb().chunks if c.path.endswith(path_end)]
    return found


def test_no_line_of_the_kb_is_lost():
    kb = load_kb()
    everything = "\n".join(c.text for c in kb.chunks)
    for line in kb.text.split("\n"):
        assert line.startswith("#") or line in everything


def test_chunks_keep_their_headings_and_whole_fee_tables():
    plans = chunk("The two plans")
    assert plans.section == "3.1"
    assert "AI FDE Accelerator" in plans.path
    assert "₹20,060" in plans.text and "₹25,000" in plans.text
    # A numbered heading inside a section doesn't change the section.
    assert chunk("1. Practical projects and hands-on experience").section == "3.3"


def test_curriculum_has_one_chunk_per_week_and_an_overview():
    week = chunk("Week 4")
    assert "RAG chunking strategies" in week.text and "Daily topics" in week.text
    assert "Model Context Protocol" not in week.text
    overview = chunk("Curriculum, week by week").text
    for theme in ("Generative AI & LLM Foundations", "Building AI Agents", "with MCP"):
        assert theme in overview


def test_conflicting_dates_travel_with_their_chunk():
    noted = {c.path.split(" > ")[-1]: c.text for c in load_kb().chunks if "disagree" in c.text}
    assert set(noted) == {"6. FDE Talent Hunt", "Prizes", "How to participate"}
    assert "29 December 2026, 11 AM" in noted["6. FDE Talent Hunt"]
    assert "7 January 2027" in noted["Prizes"]


def test_every_chunk_gets_its_own_vector_once(find, gemini, pool):
    find("drone")
    find("drone")
    index, first, second = gemini.embedded
    assert len(index) == len(load_kb().chunks)
    assert (len(first), len(second)) == (1, 1)
    with pool.connection() as conn:
        row = conn.execute("SELECT count(DISTINCT embedding::text) AS n FROM kb_embeddings")
        assert row.fetchone()["n"] == len(index)


def test_closest_chunk_comes_first(find):
    found = find("Autonomous solar-powered drone for farm yield detection")
    assert found[0].section == "5.5"
    assert len(found) == MORE_CHUNKS


def test_changed_fact_is_found_and_only_its_chunks_are_embedded(find, gemini):
    find("plans")
    changed = KnowledgeBase(load_kb().text.replace("₹25,000", "₹31,000"), load_kb().conflicts)
    found = find("Standard plan with placement support", changed)
    assert not any("₹25,000" in c.text for c in found)
    assert any("₹31,000" in c.text for c in found)
    assert all("₹31,000" in text for text in gemini.embedded[2])
    assert changed.hash != load_kb().hash


def test_follow_up_searches_with_the_previous_question(ask, gemini):
    ask("What does the Accelerator cost?", "₹20,060.", "And the other plan?")
    assert "What does the Accelerator cost?\nAnd the other plan?" in gemini.embedded[-1][0]
    assert "₹20,060" not in gemini.embedded[-1][0]
    assert search_text([{"role": "user", "text": "Hi"}]) == "Hi"


def test_model_gets_five_chunks_not_the_whole_kb(ask, gemini):
    _, turn = ask("Tell me about the drone project")
    prompt = gemini.requests[0]["system_instruction"]
    assert len(turn.chunks) == CHUNKS
    assert "solar-powered drone" in prompt
    assert len(prompt) < len(load_kb().text) / 2


def test_looks_at_more_chunks_before_saying_it_does_not_know(ask, gemini):
    gemini.replies = [text_reply("I don't know. [NOT IN KB]"), text_reply("Found it. [KB 5.5]")]
    result, turn = ask("Tell me about the drone project")
    assert (result.text, result.outcome, result.sections) == ("Found it.", "answered", ["5.5"])
    first, second = (r["system_instruction"] for r in gemini.requests)
    assert len(second) > len(first)
    assert len(turn.chunks) == MORE_CHUNKS
    assert len(gemini.embedded) == 2  # the chunks, then one question: no second search is paid for


def test_says_it_does_not_know_after_looking_once_more(ask, gemini):
    gemini.default = lambda request: text_reply("I don't have that. [NOT IN KB]")
    result, _ = ask("What is the refund policy?")
    assert (result.text, result.outcome) == ("I don't have that.", "not_in_kb")
    assert len(gemini.requests) == 2


def test_tools_are_not_run_twice_when_the_kb_has_no_answer(ask, gemini):
    gemini.replies = [tool_reply("find", {}), text_reply("No jobs. [NOT IN KB]")]
    runs = []
    tool = Tool("find", "Finds.", {"type": "object", "properties": {}},
                lambda turn, args: runs.append(1) or ToolResult([]))  # fmt: skip
    result, _ = ask("Find a job", tools=[tool])
    assert (len(runs), result.outcome) == (1, "not_in_kb")


def test_costs_go_to_the_right_place(ask, pool):
    _, turn = ask("Tell me about the drone project")
    spans = stages(pool)
    assert [s["stage"] for s in spans] == ["kb_index", "retrieve", "agent", "verify"]
    assert spans[0]["trace_id"] != turn.trace.trace_id
    assert {s["trace_id"] for s in spans[1:]} == {turn.trace.trace_id}
    assert all(s["cost_usd"] > 0 and s["input_tokens"] > 0 for s in spans)


def test_failed_embedding_is_recorded_retried_then_reported(find, gemini, pool):
    find("warm up")
    gemini.embed_errors = [503]
    assert find("drone")
    assert [s["status"] for s in stages(pool)][-2:] == ["error", "ok"]
    gemini.embed_errors = [429, 429]
    with pytest.raises(ModelUnavailable):
        find("drone")


def test_wrong_number_of_vectors_is_refused(gateway, gemini, monkeypatch):
    monkeypatch.setattr("fake_gemini.word_vector", lambda text: [0.5] * 3)
    trace = Trace(trace_id=uuid4(), environment="local")
    with pytest.raises(ModelUnavailable, match="wrong embeddings"):
        gateway.embed(trace, "retrieve", model="gemini-embedding-2", texts=["a"])
