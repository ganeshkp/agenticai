"""The UnderCover backend."""

import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

import httpx
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.engine import Engine

from backend.database import (
    claims,
    create_tables,
    customers,
    get_engine,
    payments,
    policies,
    seed,
)
from backend.payout import Benefit, Line, Payout, work_out_payout

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
engine: Engine = get_engine()


class PayoutRequest(BaseModel):
    """Inputs for UnderCover's payout rules."""

    policy_id: str
    benefit: Benefit
    lines: list[Line]
    paid_by_others: float


class DecisionRequest(BaseModel):
    """A claim decision from the agent."""

    decision: str
    payout: float
    rationale: str


class SignoffRequest(BaseModel):
    """A handler's action on a held payout."""

    handler: str
    action: Literal["approve", "reject"]
    approved_amount: float


class StepRequest(BaseModel):
    """One progress update from the agent."""

    text: str


class FailureRequest(BaseModel):
    """The reason an agent attempt failed."""

    error: str


def initialize() -> None:
    """Create product tables and seed a new database."""
    create_tables(engine)
    seed(engine, reset=False)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Prepare product data when the backend starts."""
    if os.getenv("UNDERCOVER_RESEED") == "true":
        seed(engine, reset=True)
    else:
        initialize()
    yield


app = FastAPI(title="UnderCover", lifespan=lifespan)


@app.get("/api/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


@app.get("/api/claims", operation_id="list_claims")
def list_claims() -> list[dict]:
    """List claims in queue order with their current state."""
    initialize()
    with engine.connect() as connection:
        rows = connection.execute(select(claims).order_by(claims.c.claim_id)).mappings()
        return [_claim_view(dict(row)) for row in rows]


@app.get("/api/claims/{claim_id}", operation_id="get_claim")
def get_claim(claim_id: str) -> dict:
    """Return one claim and its current state."""
    initialize()
    with engine.connect() as connection:
        row = (
            connection.execute(select(claims).where(claims.c.claim_id == claim_id))
            .mappings()
            .first()
        )
    if row is None:
        raise HTTPException(status_code=404, detail="Claim not found")
    return _claim_view(dict(row))


@app.get("/api/policies/{policy_id}", operation_id="get_policy")
def get_policy(policy_id: str) -> dict:
    """Return a customer's policy record."""
    initialize()
    with engine.connect() as connection:
        policy = connection.execute(
            select(policies.c.policy_data).where(policies.c.policy_id == policy_id)
        ).scalar_one_or_none()
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    return policy


@app.get("/api/customers/{customer_id}", operation_id="get_customer")
def get_customer(customer_id: str) -> dict:
    """Return a customer's record and claim history."""
    initialize()
    with engine.connect() as connection:
        customer = connection.execute(
            select(customers.c.customer_data).where(
                customers.c.customer_id == customer_id
            )
        ).scalar_one_or_none()
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer


@app.get("/api/policy-wording", operation_id="get_policy_wording")
def get_policy_wording() -> dict[str, str]:
    """Return the policy wording used by the claim agent."""
    return {"text": (ROOT / "data/policy_wording.md").read_text(encoding="utf-8")}


@app.post("/api/claims/{claim_id}/start", operation_id="start_claim")
def start_claim(claim_id: str) -> dict:
    """Start a waiting claim without counting a resumed attempt twice."""
    current = get_claim(claim_id)
    if current["status"] == "waiting":
        with engine.begin() as connection:
            connection.execute(
                update(claims)
                .where(claims.c.claim_id == claim_id)
                .values(
                    status="in_progress",
                    attempts=claims.c.attempts + 1,
                    error=None,
                    steps=[],
                )
            )
    elif current["status"] not in ("in_progress", "waiting_signoff"):
        raise HTTPException(status_code=409, detail="Claim is already decided")
    return get_claim(claim_id)


@app.post("/api/claims/{claim_id}/steps", operation_id="record_step")
def record_step(claim_id: str, request: StepRequest) -> dict:
    """Add one visible progress step to a claim."""
    current = get_claim(claim_id)
    with engine.begin() as connection:
        connection.execute(
            update(claims)
            .where(claims.c.claim_id == claim_id)
            .values(steps=[*current["steps"], request.text])
        )
    return get_claim(claim_id)


@app.post("/api/claims/{claim_id}/decision", operation_id="record_decision")
def record_decision(claim_id: str, request: DecisionRequest) -> dict:
    """Record one final decision and make identical retries safe."""
    current = get_claim(claim_id)
    decision = request.model_dump()
    if current["decision"] is not None:
        existing_decision = current["decision"]
        if all(existing_decision.get(key) == value for key, value in decision.items()):
            return current
        raise HTTPException(
            status_code=409, detail="A different decision is already recorded"
        )
    if request.decision not in ("approve", "decline", "refer"):
        raise HTTPException(status_code=422, detail="Unknown decision")
    if request.decision == "approve" and request.payout <= 0:
        raise HTTPException(
            status_code=422, detail="An approval needs a payout above zero"
        )
    needs_signoff = request.decision == "approve" and request.payout > float(
        json.loads((ROOT / "data/company.json").read_text(encoding="utf-8"))[
            "payout_approval_limit"
        ]
    )
    with engine.begin() as connection:
        if request.decision != "approve":
            decision_status = "decided"
        elif needs_signoff:
            decision_status = "waiting_signoff"
        else:
            decision_status = "in_progress"
        connection.execute(
            update(claims)
            .where(claims.c.claim_id == claim_id)
            .values(decision=decision, status=decision_status)
        )
    return get_claim(claim_id)


@app.post("/api/claims/{claim_id}/pay", operation_id="pay_claim")
def pay_claim(claim_id: str) -> dict:
    """Pay an approved claim once after any required handler sign-off."""
    current = get_claim(claim_id)
    decision = current["decision"]
    if decision is None or decision["decision"] != "approve":
        raise HTTPException(
            status_code=409, detail="Only an approved claim can be paid"
        )
    existing = engine.connect()
    try:
        payment = (
            existing.execute(select(payments).where(payments.c.claim_id == claim_id))
            .mappings()
            .first()
        )
    finally:
        existing.close()
    if payment is not None:
        return {"claim": current, "payment": dict(payment)}
    if decision.get("handler_action") == "reject":
        raise HTTPException(status_code=409, detail="Handler rejected the payout")
    limit = float(
        json.loads((ROOT / "data/company.json").read_text(encoding="utf-8"))[
            "payout_approval_limit"
        ]
    )
    if decision["payout"] > limit and (
        decision.get("handler_action") != "approve" or not current["approved_by"]
    ):
        raise HTTPException(status_code=403, detail="Handler sign-off is required")
    amount = decision.get("handler_amount", decision["payout"])
    paid_at = datetime.now(UTC).isoformat()
    with engine.begin() as connection:
        connection.execute(
            payments.insert().values(
                claim_id=claim_id,
                amount=Decimal(str(amount)),
                approved_by=current["approved_by"],
                paid_at=paid_at,
            )
        )
        connection.execute(
            update(claims).where(claims.c.claim_id == claim_id).values(status="decided")
        )
    return {
        "claim": get_claim(claim_id),
        "payment": {
            "claim_id": claim_id,
            "amount": amount,
            "approved_by": current["approved_by"],
            "paid_at": paid_at,
        },
    }


@app.post("/api/claims/{claim_id}/signoff", operation_id="signoff_claim")
def signoff_claim(
    claim_id: str, request: SignoffRequest, background_tasks: BackgroundTasks
) -> dict:
    """Save a handler action and resume the claim when approved."""
    current = get_claim(claim_id)
    existing = current["decision"]
    if current["status"] != "waiting_signoff":
        if (
            existing is not None
            and current["status"] in ("in_progress", "decided")
            and existing.get("handler_action") == request.action
            and existing.get("handler_amount") == request.approved_amount
            and current["approved_by"] == request.handler
        ):
            return current
        raise HTTPException(status_code=409, detail="Claim is not waiting for sign-off")
    if existing is None:
        raise HTTPException(status_code=409, detail="Claim has no payout to review")
    if request.action == "approve" and request.approved_amount <= 0:
        raise HTTPException(
            status_code=422, detail="Approved amount must be above zero"
        )
    if request.action == "reject" and request.approved_amount != 0:
        raise HTTPException(
            status_code=422, detail="Rejected payout amount must be zero"
        )
    approved_at = datetime.now(UTC).isoformat()
    decision = {
        **existing,
        "handler_action": request.action,
        "handler_amount": request.approved_amount,
    }
    with engine.begin() as connection:
        connection.execute(
            update(claims)
            .where(claims.c.claim_id == claim_id)
            .values(
                status="in_progress" if request.action == "approve" else "decided",
                decision=decision,
                approved_by=request.handler,
                approved_at=approved_at,
            )
        )
    if request.action == "approve":
        background_tasks.add_task(_resume_agent, claim_id, request.handler)
    return get_claim(claim_id)


def _resume_agent(claim_id: str, handler: str) -> None:
    """Ask the agent service to resume after the sign-off has been saved."""
    agent_url = os.getenv("UNDERCOVER_AGENT", "http://127.0.0.1:8002")
    with suppress(httpx.HTTPError):
        httpx.post(
            f"{agent_url}/resume",
            json={"claim_id": claim_id, "handler": handler},
            timeout=2,
        )


@app.post("/api/claims/{claim_id}/fail", operation_id="fail_claim")
def fail_claim(claim_id: str, request: FailureRequest) -> dict:
    """Return a failed claim to the queue for a fresh attempt."""
    current = get_claim(claim_id)
    if current["decision"] is not None:
        return current
    with engine.begin() as connection:
        connection.execute(
            update(claims)
            .where(claims.c.claim_id == claim_id)
            .values(status="waiting", error=request.error)
        )
    return get_claim(claim_id)


@app.post("/api/payout", operation_id="calculate_payout")
def calculate_payout(request: PayoutRequest) -> Payout:
    """Calculate an approved claim's payout under UnderCover's rules."""
    policy = get_policy(request.policy_id)
    return work_out_payout(
        policy, request.benefit, request.lines, request.paid_by_others
    )


def _claim_view(row: dict) -> dict:
    """Combine the source claim with mutable workflow fields."""
    return {
        **row["claim_data"],
        "status": row["status"],
        "attempts": row["attempts"],
        "decision": row["decision"],
        "steps": row["steps"],
        "approved_by": row["approved_by"],
        "approved_at": row["approved_at"],
        "error": row["error"],
    }
