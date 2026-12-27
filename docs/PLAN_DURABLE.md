# Plan: durable state

This plan adds payout rules and tracing first, then moves the product to a shared Supabase database and makes claims resumable through handler sign-off and process restarts. The claim agent becomes a hand-written LangGraph graph; the queue agent remains on `create_agent`. The existing dashboard keeps its current behavior apart from showing and submitting the required sign-off.

The Week 2 Day 3 lab is the implementation pattern for the graph, `interrupt()`, `PostgresSaver`, synchronous execution and `durability="sync"`. The Week 2 Day 1 lab is the pattern for the payout tool and Langfuse callback tracing. Where either lab differs from this brief, this brief takes precedence.

## Phase 1: payout operation and claim tracing

Bring the tested payout rules from `labs/week2day1_payout.py` into the product. Read the approval limit from `data/company.json`, expose a backend payout operation, and give the claim agent a tool that calls it. Add Langfuse tracing around each claim's work, using a session name that includes the claim and thread so resumed work can be found with the original work.

- [x] `uv run pytest agent/tests backend/tests` passes with external connection and model settings overridden; payout tests cover line limits, paid-by-others, deductible, benefit maximum, zero payout and the configured sign-off threshold without contacting a model or Supabase.
- [x] The payout API operation has an `operation_id`, one-line docstring and no optional inputs; API tests verify its input and the returned calculation, payout and sign-off flag.
- [x] Agent tests with a stub model show that an approved claim calls the payout tool and uses its result, and that the claim agent no longer exposes `pay_claim`.
- [x] Offline tracing tests show a claim's model and tool work share one Langfuse session named from the claim and thread, and that tracing is skipped when credentials are absent.

## Phase 2: one SQLAlchemy Core database for SQLite and Supabase

Replace the backend's direct SQLite persistence with SQLAlchemy Core queries that run on both SQLite and Postgres. Keep SQLite as the default for tests and local runs without `DATABASE_URL`; use Supabase only when `DATABASE_URL` is set. Put application tables and the LangGraph checkpointer tables in the `undercover` schema on Postgres. Make reseeding safe and cap each process at four connections.

- [x] Backend persistence tests pass against isolated SQLite, including a clean reseed and a second reseed without duplicate or stale claims.
- [x] Repository database tests exercise the same SQLAlchemy Core query functions on SQLite and cover claim, decision, payment and sign-off records.
- [x] A configuration test verifies that an unset `DATABASE_URL` selects SQLite and a set value selects Postgres with `search_path=undercover` and a pool capped at four connections.
- [x] The checkpointer setup is configured to create/use its tables in `undercover`, and its Postgres connection pool is capped at four.

## Phase 3: claim graph, checkpointing and agent service

Replace the claim agent's `create_agent` flow with the lab-style graph and explicit state, nodes and edges. Preserve the current step recording, refusal feedback and 30-call ceiling. Save synchronously after each graph step. Add a small HTTP service for graph invocations and resume requests; keep `uv run -m agent` as the CLI entry point and make `npm run dev` start the service using `UNDERCOVER_AGENT` or `http://127.0.0.1:8002`.

- [x] Stub-model graph tests verify the agent/tool loop, step-by-step claim progress, refusal feedback through tool messages, and stopping after at most 30 model calls.
- [x] A graph interrupted at a test checkpoint resumes with its saved state and does not repeat already completed model/decision work; checkpoint writes use `durability="sync"`.
- [x] Agent service tests verify starting a claim and resuming an existing thread through HTTP without calling a real model or Supabase.
- [x] CLI tests verify that a new queue run first finds and resumes previously stopped or signed-off claims, and that a completed queue run exits cleanly.
- [x] The dev start command launches backend, dashboard and agent service on Windows-compatible commands, with the service defaulting to port 8002 and honoring `UNDERCOVER_AGENT`.

## Phase 4: sign-off, payment and idempotent recovery

Route every approved claim through a graph payment step. If the backend payout operation says sign-off is needed, pause with LangGraph `interrupt()` and leave the claim waiting for sign-off. A dashboard sign-off saves handler and timestamp, marks the claim in progress and requests resume from the agent service without waiting for payment. If the service is unavailable, preserve the sign-off for the next queue run. Enforce payment authorization in the backend and make repeated decision or payment steps safe.

- [x] Stub-model tests cover an approval at or below the configured limit paying directly, and an approval over it pausing without payment until a handler approves the proposed or custom amount.
- [x] A handler approval resumes the claim and pays the selected amount once; handler rejection closes the claim without payment.
- [x] A sign-off resume test verifies the claim becomes in progress, the payment records handler and time, and payment happens once; a repeated resume remains one payment.
- [x] A backend test verifies any payout over the configured limit is rejected unless a saved sign-off exists, regardless of the caller.
- [x] Idempotency tests verify a repeated identical decision or payment returns the existing claim/result, while a different decision on a decided claim is refused.
- [x] Error recovery tests verify a claim that fails with an error returns to the queue and starts a fresh attempt, while a claim interrupted by process stop resumes at its last checkpoint with the same attempt and one decision.
- [x] Dashboard/API tests verify handlers can approve a proposed or custom amount or reject the payout, the handler and time are recorded, and a failed agent-service call does not undo the saved approval.

## Phase 5: end-to-end checks, live acceptance and documentation

Connect the dashboard sign-off to the agent service and update the product documents to describe the new behavior. Keep automated checks independent of credentials and external services. Then perform the brief's bounded acceptance checks against the configured Supabase project and Langfuse, if credentials are available.

- [x] `npm run check` passes with external connection and model settings overridden; tests use stub models and SQLite only.
- [x] Playwright e2e tests use a stand-in agent service on port 8003 and verify a dashboard sign-off reaches it; they do not call the service started by `npm run dev`.
- [x] `docs/SPEC.md` updates only the queue-work description needed for resume/sign-off and leaves its Rules section unchanged; `docs/TECH_STACK.md`, `docs/PROCESS.md`, and `docs/STATUS.md` reflect the implemented architecture and commands.
- [ ] With `.env` restored and Supabase reseeded, a default-model queue run capped at five claims works five claims; an over-limit claim waits, then after dashboard sign-off shows paid within five seconds with handler and time.
- [ ] A claim stopped after initial graph steps resumes on the next run with the same thread and attempt count and one decision.
- [ ] During that bounded live run, the Supabase MCP view of `pg_stat_activity` shows no more than 12 connections for the `postgres` user.
- [ ] Langfuse API evidence for a held claim shows traces from before and after sign-off in the same session.

## Sidenote from the brief

For consistency with the course, read `labs/week2day3.ipynb` and build the solution in the same style as the lab. Where the lab and this brief differ, follow the brief.
