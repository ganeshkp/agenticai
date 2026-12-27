# Status

A hello-world skeleton with every check in place:

- `backend/`: one route, `GET /api/health`
- `agent/`: the entry point `run(claim_id, thread_id)`, with one tool that calls the health route
- `dashboard/`: one page that shows whether the backend is up
- `e2e/`: one test of that page

Nothing of UnderCover is built yet. Update this file as you build.

## Week 2 Day 3 lab approval feedback

`labs/week2day3.ipynb` accepts `approved` and `note` in the handler's resume
answer. Approval pays; rejection sends feedback back to the agent to reconsider.
A revised approval over $1,000 pauses again, while an approval at or below the
limit pays automatically. Handler-only resume commands still approve as before.
After editing an open notebook, rerun the approval definition and graph-building
cell before resuming an existing paused thread with its original `config`.
Offline regression tests in `agent/tests/test_lab_approval.py` exercise the
notebook's graph with scripted decisions and an in-memory checkpointer.
