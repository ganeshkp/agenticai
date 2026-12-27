"""HTTP entry point for the UnderCover claim agent."""

from fastapi import FastAPI
from pydantic import BaseModel

from agent.main import run

app = FastAPI(title="UnderCover Agent")


class ClaimRequest(BaseModel):
    """Claim and thread to run."""

    claim_id: str
    thread_id: str


class ResumeRequest(BaseModel):
    """Claim and handler sign-off to resume."""

    claim_id: str
    handler: str


@app.post("/run", operation_id="run_claim")
def run_claim(request: ClaimRequest) -> dict:
    """Run one claim in the durable agent graph."""
    return run(request.claim_id, request.thread_id)


@app.post("/resume", operation_id="resume_claim")
def resume_claim(request: ResumeRequest) -> dict:
    """Resume a held claim after handler sign-off."""
    return run(request.claim_id, approved_by=request.handler)


@app.get("/api/health", operation_id="agent_health")
def health() -> dict[str, str]:
    """Check that the agent service is running."""
    return {"status": "ok"}
