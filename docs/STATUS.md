# Status

The durable state build is implemented. UnderCover has a claims queue, a
dashboard, payout rules in the backend, and a LangGraph claim agent that can
pause for handler sign-off and continue from saved state.

- `backend/`: FastAPI operations for claims, policies, customers, payout
  calculation, decisions, progress, sign-off and payment. SQLAlchemy Core uses
  SQLite when `DATABASE_URL` is absent and Postgres/Supabase when it is set.
- `agent/`: the claim graph, a small HTTP service and a queue CLI. The graph
  uses PostgresSaver in the `undercover` schema when `DATABASE_URL` is set and
  an in-memory checkpointer for offline runs and tests.
- `dashboard/`: the queue, full claim story, agent decision and progress, and
  handler review for payouts over the configured limit. A handler can approve
  the proposed payout, enter another amount, or reject it. The dashboard
  refreshes claim state every second while open.
- `e2e/`: Playwright uses a stand-in agent service on port 8003.

## Running the product

Install dependencies with `uv sync` and `npm install`. Put `OPENROUTER_API_KEY`
in the root `.env`. Set `DATABASE_URL` to the Supabase session-pooler connection
string to use the hosted database; otherwise the app creates
`data/undercover.db` locally. `npm run dev` starts the backend, agent service
and dashboard.

Run the queue or one claim from another terminal:

```bash
uv run -m agent
uv run -m agent CLM-1001
uv run -m agent --limit 5
```

The queue run resumes in-progress claims first, then works waiting claims in
claim-id order. A claim that fails returns to waiting and starts a fresh attempt
the next time it is run. A claim paused for sign-off stays saved until a handler
signs off in the dashboard.

## Langfuse tracing

Keep these settings in the root `.env`. Shell environment variables take
precedence over `.env`:

```dotenv
LANGFUSE_PUBLIC_KEY=your-project-public-key
LANGFUSE_SECRET_KEY=your-project-secret-key
LANGFUSE_BASE_URL=https://cloud.langfuse.com
LANGFUSE_TRACING_ENVIRONMENT=development
LANGFUSE_TRACING_ENABLED=true
```

Each run creates a trace in a Langfuse session named `<claim_id>:<thread_id>`.
Resumed work uses the same session. The native LangChain callback captures model
generations and tool calls. Tracing is skipped when keys are missing or
`LANGFUSE_TRACING_ENABLED=false`. Each completed or failed run flushes the
shared client.

## Checks

Run `npm run check` for Python lint, types, tests and coverage, TypeScript
formatting, lint, types and tests, and Playwright end-to-end tests. Unit tests use
SQLite and stub models; they do not call OpenRouter, Supabase or Langfuse.

The hosted Supabase and Langfuse acceptance checks in `docs/PLAN_DURABLE.md`
are still pending. Local verification overrides external connection settings
and uses isolated SQLite databases.
