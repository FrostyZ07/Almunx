# Contracts

What Batch 1 built that later batches rely on. Changing anything here needs the user's OK and a note under "Changes" at the end.

## Who fills in what

These files already exist, are already connected, and do nothing yet. Fill them in; don't edit the files that call them.

| File | Batch | Must provide |
|---|---|---|
| `backend/app/agent/verifier.py` | 2 | `review(turn, draft) -> Review`. The draft still has its tags. |
| `backend/app/routes/resume.py`, `app/resume/` | 3 | `router`, and `profile_for_prompt(conn, user_id) -> str \| None` in `profile.py` |
| `backend/app/jobs/tools.py` | 4 | `TOOLS: list[Tool]` |
| `backend/app/worker.py` | 5 | `start(app)`, `wake()`, `stop()` |
| `backend/app/routes/feedback.py`, `dashboard.py` | 5 | `router` |
| `frontend/src/resume/AttachButton.tsx` | 3 | Composer button. Call `onDone` to reload the chat. |
| `frontend/src/jobs/JobCards.tsx` | 4 | Cards inside a reply |
| `frontend/src/feedback/FeedbackButtons.tsx` | 5 | Buttons under a reply |
| `frontend/src/dashboard/Dashboard.tsx` | 5 | The page at `/dashboard` |

Put new styles in a CSS file beside your component and import it there. Don't edit `styles.css`.

## Gateway: `app/llm/gateway.py`

Every Gemini and jobs portal call goes through it. Never call either directly.

```python
gateway.generate(trace, stage, *, model, system, input,
                 tools=None, schema=None, thinking=None, max_output_tokens=2048) -> ModelReply
with gateway.tool_span(trace, "job_search"): ...   # for non-model calls
```

- **Input:** a string, or Interactions API steps. `history_steps()` makes them from messages.
- **JSON output:** pass a JSON Schema as `schema`, then parse `reply.text` and validate it.
- **Failure:** raises `ModelUnavailable` after one retry. `DailyCapReached` is a kind of `ModelUnavailable`.
- **Stages:** `agent`, `verify`, `turn_analysis`, `resume_extract`, `job_search`, `job_rank`. Evals add `judge`.
- **Time:** a `Trace` allows 90 seconds in total for all its calls. Background work makes its own `Trace` with the same `trace_id`, so its cost still counts towards that query.
- **Models** come from `settings.model_agent`, `model_verify`, `model_label`, `model_rank` and `model_judge`.
- **Evals** use `environment="eval"` and a client made with `GEMINI_EVAL_API_KEY`.

Never put resume text, message text or the MCP link in a span, a log line or an exception that gets logged.

## Agent: `app/agent/`

`run_turn(turn, tools=TOOLS) -> TurnResult` answers the last message in `turn.history`. It saves no messages, so evals can call it directly. Shapes are in `types.py`.

- **Swapping facts or dates in evals:** pass your own `KnowledgeBase(text)` as `turn.kb`, and your own `turn.now`.
- **Tags:** the model writes `[KB 3.1]` after facts and `[NOT IN KB]` when it can't answer. `split_tags()` removes them and drops section numbers that don't exist.
- **Review:** return a `problem` to block a draft. The loop asks for one rewrite, then sends `SAFE_REPLY`. With no problem, set `verification` to `verified`, `skipped`, or `unverified` if the verifier itself failed.
- **Tools:** `run(turn, arguments) -> ToolResult(data, cards)`. The model sees `data`; the user sees `cards`. Tool results are added to `turn.evidence` for the verifier. If a tool raises, the model is told it isn't working. At most 3 tool steps per draft.
- **After a rewrite** the model may call a tool again, which adds its cards a second time. Batch 4 must remove duplicates by job id.

## Database

Tables are in `backend/migrations/`. `001`: `tasks`. `010`: `releases`, `users`, `conversations`, `messages`, `spans`, `model_prices`. Never edit a migration that has been committed; add a new one in your range (Batch 2 uses 020-029, and so on).

- **`spans.trace_id` is the user message's `id`.** A reply points to the same message through `messages.reply_to`.
- `input_tokens` includes `cached_tokens`. `output_tokens` excludes `thinking_tokens`.
- `spans.environment` is `local`, `production` or `eval`. User analytics must leave out `eval`.
- `outcome = 'not_in_kb'` marks a knowledge gap.
- `users.profile` and `users.preferences` are JSON columns for Batch 3.
- **Tasks:** after each reply the chat route adds `kind = 'turn_analysis'` with `payload = {"message_id": <user message id>}`, then calls `worker.wake()`. Until Batch 5, these stay queued.

### `users.profile`

```json
{
  "headline": "Backend developer",
  "years_experience": 3.5,
  "skills": ["Python", "FastAPI"],
  "roles": [{"title": "Software Engineer", "years": 2.0, "summary": "Built payment APIs"}],
  "education": [{"degree": "B.Tech", "field": "Computer Science"}]
}
```

`users.preferences`: `{"role": str | null, "location": str | null, "remote": "yes" | "no" | "any" | null}`. No names, emails, phone numbers or addresses in either column.

## HTTP API

Everything is under `/api` and is never cached. Errors are `{"detail": "text that can be shown to the user"}`.

| Call | Returns |
|---|---|
| `GET /conversations` | `[{id, title, updated_at, last_message}]` |
| `GET /conversations/{id}/messages` | `[Message]`, oldest first |
| `GET /conversations/{id}/usage` | `Usage` |
| `POST /messages` `{conversation_id, client_message_id, text}` | The reply, as a `Message` |

- The client makes both ids. Sending the same `client_message_id` again returns the same reply, or tries again if there wasn't one.
- `409`: still answering in this chat. `429`: too many messages. `503`: Gemini is unavailable; retry with the same ids.
- `Message` and `Usage` are typed in `frontend/src/api.ts`. Use its `api()` helper for new calls.
- **Users:** use `User` from `app/session.py` in routes that save something, and `OptionalUser` in routes that only read. Always filter by the user's id, and answer 404 for things that aren't theirs.

## Running and testing

- `cd backend; uv run pytest` needs no setup: it starts its own Postgres and uses a fake Gemini. `tests/fake_gemini.py` sits under the real SDK, so requests and replies are still checked. Set `TEST_DATABASE_URL` to test on Neon instead.
- **Offline app:** the `api-offline` and `web` entries in `.claude/launch.json`. Replies are scripted; a message containing "fail" makes Gemini fail.
- **Before committing:** `uv run ruff check app tests`, `uv run ruff format app tests`, and `npm run build` in `frontend`.
- **Refreshing the KB:** `uv run --no-project scripts/update_kb.py` from the root, then read the diff.

## Changes

None yet.
