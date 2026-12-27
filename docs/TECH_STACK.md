# Tech stack

- `backend/`: FastAPI and SQLAlchemy Core. It uses SQLite by default and the Postgres database in `DATABASE_URL` when set. Postgres connections use the `undercover` schema and a pool of at most four connections per process. Every API operation has an `operation_id`, a one-line docstring and no optional inputs. Paying a claim is a separate backend operation that enforces the approval limit and saved handler-approved amount.
- `agent/`: a hand-written LangGraph graph for claim decisions, with PostgresSaver checkpoints when `DATABASE_URL` is set. The graph uses synchronous execution and `durability="sync"`. The queue runner remains a regular Python entry point. The agent service runs on port 8002 by default and can be changed with `UNDERCOVER_AGENT` on the backend or `UNDERCOVER_BACKEND` on the agent.
- `dashboard/`: React, Vite and TypeScript. It shows the queue, claim details, decision and live progress. Handlers can approve the proposed payout, set a custom amount, or reject an over-limit payout.
- `e2e/`: Playwright tests, including a stand-in agent service on port 8003.
- `data/`: the business data used to seed claims, policies and customers. The agent receives records only through the backend API and never sees `data/evals/`.

The payout rules in `backend/payout.py` come from the Week 2 Day 1 lab and use the approval limit in `data/company.json`. Langfuse traces group work by a session named from the claim id and thread id, so work before and after a sign-off can be found together.

Python 3.12 with uv, all in the root `pyproject.toml`. Node 26. The OpenRouter key is `OPENROUTER_API_KEY` in `.env`.
