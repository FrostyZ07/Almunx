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
gateway.embed(trace, stage, *, model, texts) -> list[list[float]]   # one vector per text
with gateway.tool_span(trace, "job_search"): ...   # for non-model calls
```

- **Input:** a string, or Interactions API steps. `history_steps()` makes them from messages.
- **JSON output:** pass a JSON Schema as `schema`, then parse `reply.text` and validate it.
- **Failure:** raises `ModelUnavailable` after one retry. `DailyCapReached` is a kind of `ModelUnavailable`.
- **Stages:** `retrieve`, `kb_index`, `agent`, `verify`, `turn_analysis`, `resume_extract`, `job_search`, `job_rank`. Evals add `judge`.
- **Time:** a `Trace` allows 90 seconds in total for all its calls. Background work makes its own `Trace` with the same `trace_id`, so its cost still counts towards that query.
- **Models** come from `settings.model_agent`, `model_verify`, `model_label`, `model_rank`, `model_judge` and `model_embed`.
- **Evals** use `environment="eval"` and a client made with `GEMINI_EVAL_API_KEY`.

Never put resume text, message text or the MCP link in a span, a log line or an exception that gets logged.

## Agent: `app/agent/`

`run_turn(turn, tools=TOOLS) -> TurnResult` answers the last message in `turn.history`. It saves no messages, so evals can call it directly. Shapes are in `types.py`.

- **Retrieval:** every turn searches first. The model gets the 5 closest chunks (`turn.chunks`), or 10 on a second look when the draft says `[NOT IN KB]` and no tool was used. Check drafts against `turn.chunks`, not the whole `turn.kb`.
- **Chunks** come from `kb.chunks`. `kb/conflicts.json` holds facts on which Alumnx's documents disagree; each note is added to the chunk it concerns. After a KB refresh, `test_conflicting_dates_travel_with_their_chunk` fails if a note no longer matches anything.
- **Search on its own:** `search(gateway, trace, settings, kb, text)` in `app/agent/retrieval.py`. Draft cases are in `evals/cases/retrieval.jsonl`; the user hasn't checked the expected answers yet.
- **Swapping facts or dates in evals:** pass your own `KnowledgeBase(text)` as `turn.kb`, and your own `turn.now`.
- **Tags:** the model writes `[KB 3.1]` after facts and `[NOT IN KB]` when it can't answer. `split_tags()` removes them and drops sections the model wasn't given.
- **Review:** return a `problem` to block a draft. The loop asks for one rewrite, then sends `SAFE_REPLY`. With no problem, set `verification` to `verified`, `skipped`, or `unverified` if the verifier itself failed.
- **Tools:** `run(turn, arguments) -> ToolResult(data, cards)`. The model sees `data`; the user sees `cards`. Tool results are added to `turn.evidence` for the verifier. If a tool raises, the model is told it isn't working. At most 3 tool steps per draft.
- **After a rewrite** the model may call a tool again, which adds its cards a second time. Batch 4 must remove duplicates by job id.

## Database

Tables are in `backend/migrations/`. `001`: `tasks`. `010`: `releases`, `users`, `conversations`, `messages`, `spans`, `model_prices`. `011`: `kb_embeddings`. `020`: `eval_runs`, `eval_results`. `050`: `feedback`, `question_labels`, `review_decisions`. Never edit a migration that has been committed; add a new one in your range (Batch 2 uses 020-029, and so on).

- **`spans.trace_id` is the user message's `id`.** A reply points to the same message through `messages.reply_to`.
- `kb_index` spans have their own `trace_id` and no conversation, so preparing the KB is never charged to a question.
- `input_tokens` includes `cached_tokens`. `output_tokens` excludes `thinking_tokens`.
- `spans.environment` is `local`, `production` or `eval`. User analytics must leave out `eval`.
- `outcome = 'not_in_kb'` marks a knowledge gap.
- `users.profile` and `users.preferences` are JSON columns for Batch 3.
- **Tasks:** after each reply the chat route adds `kind = 'turn_analysis'` with `payload = {"message_id": <user message id>}`, then calls `worker.wake()`.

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

### Resume (Batch 3)

| Call | Returns |
|---|---|
| `GET /resume` | `{profile, preferences, free_tier}`; the first two may be null |
| `POST /resume?conversation_id=&client_message_id=` with the file as the raw body | The same, and adds an upload note and a reply to the chat |
| `POST /resume/sample` `{conversation_id, client_message_id}` | The same, using the made-up resume |
| `PUT /resume/preferences` `{role, location, remote}` | The same |
| `DELETE /resume` | The same, now empty |

- **Batch 4:** read `users.profile` and `users.preferences` with `turn.user_id`. `Profile` and `Preferences` in `app/resume/profile.py` describe them. No profile means the person must be asked for a resume.
- **Batch 4:** once job search works, update `REPLY` in `app/routes/resume.py` to offer it.
- **Batch 5:** resume uploads don't add a `turn_analysis` task, because there is no question to label.
- Never use a normal form upload for resumes. FastAPI writes those to disk when they're over 1 MB.
- Chat messages hold no resume details, so that deleting a profile really removes them.
- **Dialogs opened from the composer** must use a portal and stop their forms' submit events, or saving them sends the chat message.

### Feedback and dashboard (Batch 5)

| Call | Returns |
|---|---|
| `PUT /feedback/{reply id}` `{label}` | The saved rating: `happy`, `neutral`, `unhappy`, or null to take it back |
| `POST /dashboard/session` `{passcode}` | Signs in for 12 hours, using a cookie signed with the passcode |
| `GET /dashboard/overview`, `gaps`, `conversations`, `health`, each with `?days=` | One dashboard page |
| `GET /dashboard/conversations/{id}` | One chat, with `feedback` (human) and `ai_feeling` on each reply |
| `GET /dashboard/review`, `POST /dashboard/review/{reply id}` `{cause, note}` | Open items; closing one |

- **Two sources, never merged:** `feedback.source` is `human` or `ai`, one row each per reply. Where one label is needed, the human one wins.
- **Labels** are made in `app/feedback/labels.py` by the worker. A message also corrects the AI label of the reply before it.
- **The review queue isn't stored.** It comes from ratings and outcomes; only decisions are saved, in `review_decisions`. `urgency()` in `app/feedback/review.py` sets the order.
- **New background work:** add a `kind` in `worker.run_one`. Tasks get 3 attempts. `last_error` holds only the error's type, never chat text.
- **Batch 4:** "Not relevant" with a reason on job cards is still to do, with its table.
- **Offline passcode:** `offline-demo`. The offline app labels messages containing "useless" as unhappy and "thank" as happy.

### Reply check and evals (Batch 2)

- **Order of checks:** `checks.find_problem` first (numbers from 13 up, links, email addresses, section tags; no model call), then one model call that compares the reply with the same evidence. If that call breaks, the reply goes out as `unverified`.
- **Evidence** is `turn.chunks`, `turn.evidence`, `turn.profile`, the chat, our contact details and today's date. **Batch 4:** anything a job reply may state must be in the tool's `data`, or it gets blocked.
- **Which replies skip the model call:** `needs_model_check()` in `app/agent/verifier.py`.
- **Cases:** `evals/cases/*.jsonl`. `source` must be an exact quote from the Knowledge Base. After an edit, run `run.py review` to update `evals/REVIEW.md`; a test checks this.
- **Approval:** `run.py approve <set>` records that a person checked a set. Only the user decides that. Editing a case withdraws it, and results show how many cases are still drafts.
- **Adding a set** (Batches 4 and 6): add it to `SETS` in `cases.py`, answer it in `Runner._answer`, and add its gate in `_gates`.
- **Results:** `eval_runs.summary` is what the dashboard shows. `eval_results` has every reply and the reason it passed or failed.
- **Database:** evals use `DATABASE_URL`, or a private local database without one.
- **In tests,** `FakeGemini` keeps reply checks apart in `checked`. They pass unless you queue a problem in `verdicts`.

## Running and testing

- `cd backend; uv run pytest` needs no setup: it starts its own Postgres and uses a fake Gemini. `tests/fake_gemini.py` sits under the real SDK, so requests and replies are still checked. Set `TEST_DATABASE_URL` to test on Neon instead.
- **Offline app:** the `api-offline` and `web` entries in `.claude/launch.json`. Replies are scripted; a message containing "fail" makes Gemini fail.
- **Before committing:** `uv run ruff check app tests ../evals`, `uv run ruff format app tests ../evals`, and `npm run build` in `frontend`.
- **Evals:** `uv run python ../evals/run.py` in `backend`. The top of that file lists every option. They need a real Gemini key, and use its quota: about 520 requests for everything, about 190 with `--smoke`.
- **Refreshing the KB:** `uv run --no-project scripts/update_kb.py` from the root, then read the diff.

## Changes

- **Batch 2:** `settings.verify_replies` (evals only) turns the reply check off. `label_turn` is split, so evals can call `classify` directly. The release number now also depends on the checker's instructions.
- **Batch 5:** `Message` has a new field, `feedback`: the person's own rating. `FeedbackButtons` receives it as `saved`.
- **Batch 5:** `_with_usage` in `app/routes/chat.py` is now `with_details`, and is public.
- **Batch 5:** the welcome message says that the Alumnx team may read chats.
- **Batch 1b:** the model no longer gets the whole Knowledge Base. `system_prompt()` takes chunks, `split_tags()` takes the allowed section numbers, and `Turn` has `chunks`.
- **Batch 1b:** all models are now `gemini-3.1-flash-lite`, including the judge, plus `gemini-embedding-2`.
- **Batch 4:** add the tool rules from the prompt we sent Alumnx (when to use each tool, never invent a job) to `RULES`. They were left out because the tools don't exist yet.
- **Batch 3:** `require_owner` and `check_user_limits` in `app/routes/chat.py` are now public, for reuse in other routes.
- **Batch 3:** `AttachButton`'s `onDone` now also refreshes the chat list, so a chat that starts with an upload appears there.
- **Batch 3:** new setting `GEMINI_FREE_TIER` controls the upload notice. Set it to `false` when credits arrive.
