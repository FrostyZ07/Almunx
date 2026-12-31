# Alumnx AI Assistant: Agent Architecture

A WhatsApp-style web assistant that answers program questions from the Alumnx Knowledge Base, matches resumes to Alumnx jobs, and improves from user feedback.

**Principle:** choose the easiest solution that meets the need, and prove it with evals.

```mermaid
flowchart TD
    U["User: question or resume"] --> A["Agent: Gemini<br/>full Knowledge Base, chat memory, resume profile"]
    A -->|Program question| K["Answer from Knowledge Base<br/>or say it isn't there"]
    A -->|Job keyword| S["Tool: search_jobs"]
    A -->|Resume match| R["Tool: recommend_jobs<br/>preferences, search, judge, score"]
    S --> M["Alumnx Jobs MCP<br/>search only, never post_job"]
    R --> M
    M --> C
    K --> C["Code checks + verifier"]
    C -->|Not supported| X["Rewrite once, else safe reply"]
    X --> O
    C -->|Supported| O["Reply or job cards with links"]
    O --> F["Feedback: from the user,<br/>or AI-evaluated sentiment"]
    F --> D[("Postgres: chats, tokens,<br/>cost, traces, feedback")]
    D --> B["Dashboard + review queue"]
    B --> E["Person finds the cause<br/>and adds an eval case"]
    E --> G{"Evals pass?"}
    G -->|No| E
    G -->|Yes| N["New release"]
    N --> A
```

## Key decisions

| Decision | Reason |
|---|---|
| Whole Knowledge Base in the prompt, no RAG | It is only about 8k tokens, so there is no retrieval step to miss a fact |
| One agent, two tools, no framework | There are two jobs to do, and a short loop is easy to trace and explain |
| A verifier checks factual replies before sending | A confident wrong fee or date is the worst failure |
| Gemini judges each job; code filters, scores and adds links | Ranking is repeatable and links can't be invented |
| Every model and tool call is recorded in Postgres | One source for tokens, cost, tracing, evals and the dashboard |

## Evals that block a release (*targets*)

- Knowledge Base facts at least 95% correct, with zero invented facts on trap questions
- At least 80% good jobs in the top 3, and better than the portal's own order
- 100% of safety cases passed, and 100% of job links from the portal

## Production

Versioned releases with rollback, retries and an honest message when the portal is down, rate limits, outside uptime checks, and no resume files kept. Feedback never changes the assistant automatically: a person reviews it, and each fix to an answer or job match adds a new eval case.

**Stack:** React on Vercel, FastAPI on Render, Postgres on Neon (all free tiers), Gemini API, MCP Python SDK. `gemini-3.5-flash-lite` does the live work and `gemini-3.8-flash` judges the evals, because the free tier allows too few 3.8 Flash requests for a live app.
