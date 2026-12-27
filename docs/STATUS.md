# Status

A hello-world skeleton with every check in place:

- `backend/`: one route, `GET /api/health`
- `agent/`: the entry point `run(claim_id, thread_id)`, with one tool that calls the health route
- `dashboard/`: one page that shows whether the backend is up
- `e2e/`: one test of that page

The claims pilot is not built yet. The starter agent now has optional Langfuse
tracing, using the native LangChain integration and Langfuse Python SDK 5.3.0.

## Running the starter

Install dependencies with `uv sync` and `npm install`. Start the backend and
dashboard with `npm run dev`. In another terminal, run the starter agent:

```bash
uv run python -c "from agent.main import run; print(run('CLM-1001', 'thread-1'))"
```

This only checks backend health and returns a greeting. It does not decide claims.

## Langfuse tracing

Keep these settings in the root `.env` file. Shell environment variables take
precedence over `.env`:

```dotenv
LANGFUSE_PUBLIC_KEY=your-project-public-key
LANGFUSE_SECRET_KEY=your-project-secret-key
LANGFUSE_BASE_URL=https://cloud.langfuse.com
LANGFUSE_TRACING_ENVIRONMENT=development
LANGFUSE_TRACING_ENABLED=true
```

Use the base URL for your project's region or self-hosted instance. SDK v5 needs
Langfuse Cloud or self-hosted Langfuse 4.59.0 or newer. Tracing is skipped when any
of the three connection settings is missing, or when
`LANGFUSE_TRACING_ENABLED=false`.

Each `run()` creates a `run-undercover-agent` trace. The root contains the claim
ID and final reply; `claim_id` metadata supports filtering, and `thread_id` becomes
the session ID. The native callback nests model generations and tool calls,
including model names, reported token usage, timing and errors. Langfuse can
calculate costs where it recognizes the model's pricing. Observations use the
configured environment, defaulting to `development`.

The shared client batches observations; each completed or failed run flushes them
before returning. This suits the starter's short scripts. A callback is created
per run to keep invocation state separate. Tests use an in-memory exporter and
stub models; they never send traces to the configured project.

The current agent sends only a claim ID, its greeting instructions, the health
tool's result and the model's reply. Credentials and model objects are not passed
as trace inputs. Before adding personal claim documents, define masking for that
new data using Langfuse's
[masking guidance](https://langfuse.com/docs/observability/features/masking).

Run `npm run check` for lint, formatting, types, coverage and end-to-end tests.

## Notebook kernel after dependency updates

Restart the notebook's `.venv` kernel after `uv sync` changes installed packages,
then rerun the setup cells in order. A running kernel can retain old SDK code
while loading new modules from disk. In particular, upgrading Langfuse v4 to v5
in a running kernel can cause `No module named 'langfuse.api.dataset_run_items'`
during experiments. The notebook's `run_experiment()` interface remains supported;
v5 removed the legacy dataset-run API used by old in-memory SDK code. Start with
`TINY = True` when verifying an experiment after restarting.

## Week 2 Day 3 lab approval feedback

`labs/week2day3.ipynb` accepts `approved` and `note` in the handler's resume
answer. Approval pays; rejection sends feedback back to the agent to reconsider.
A revised approval over $1,000 pauses again, while an approval at or below the
limit pays automatically. Handler-only resume commands still approve as before.
After editing an open notebook, rerun the approval definition and graph-building
cell before resuming an existing paused thread with its original `config`.
Offline regression tests in `agent/tests/test_lab_approval.py` exercise the
notebook's graph with scripted decisions and an in-memory checkpointer.
