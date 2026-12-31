# Alumnx AI Assistant: Agent Architecture

A WhatsApp-style web assistant that answers program questions from the Alumnx Knowledge Base, matches resumes to Alumnx jobs, and improves from user feedback.

**Principle:** choose the easiest solution that meets the need, and prove it with evals.

```mermaid
flowchart TD
    subgraph PREP["Before any chat: prepare the Knowledge Base"]
        direction LR
        KB["Alumnx Knowledge Base"] --> CH["Split by heading<br/>about 50 chunks, no overlap"] --> EM["Gemini Embedding 2<br/>768 numbers per chunk"]
    end
    EM --> VDB[("Vector store<br/>Neon Postgres + pgvector")]
    U["User message"] --> Q["Embed the question<br/>with the previous one"]
    CV["Resume: PDF or Word"] --> P["Remove contact details,<br/>save a short profile"]
    Q --> R["Retrieve the 5 closest chunks"]
    VDB --> R
    subgraph AGENT["The agent"]
        SP["1. SYSTEM PROMPT<br/>rules, sources, dates, safety"] --> LLM["2. LLM<br/>Gemini 3.1 Flash-Lite"]
        LLM <-->|"job request"| TL["3. TOOLS<br/>search_jobs, recommend_jobs"]
    end
    R -->|"relevant chunks only"| LLM
    P --> LLM
    TL <--> MCP["Alumnx Jobs MCP<br/>2 search tools, never post_job"]
    LLM --> C{"Checks: numbers, links, sources,<br/>then is every claim supported?"}
    C -->|"answer not in chunks"| W["Search again with 10 chunks, once"]
    W --> LLM
    C -->|"unsupported claim"| X["Rewrite once,<br/>else safe reply"]
    X --> O
    C -->|"pass"| O["Reply with source and cost,<br/>or job cards with links"]
    O --> F["User rating and AI sentiment label,<br/>stored separately"]
    F --> D["Dashboard: tokens, cost,<br/>knowledge gaps, review queue"]
    classDef part fill:#d9fdd3,stroke:#075e54,stroke-width:3px,color:#000
    class SP,LLM,TL part
```

## Key decisions

| Decision | Reason |
|---|---|
| Send only the 5 closest Knowledge Base chunks (about 1,000 tokens instead of 7,800) | Alumnx asked for retrieval. It cuts the estimated cost of a question to about a third |
| Split by heading, vectors in pgvector | Each heading is already one topic, and Postgres is already there |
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

**Stack:** React on Vercel, FastAPI on Render, Postgres on Neon (all free tiers), pgvector, Gemini API, MCP Python SDK. `gemini-3.1-flash-lite` does all the text work, as Alumnx asked, and `gemini-embedding-2` makes the vectors.
