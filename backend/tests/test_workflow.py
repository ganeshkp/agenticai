"""Tests for claim persistence, sign-off and idempotent payment."""

from unittest.mock import Mock

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import func, select

import backend.main as api
from backend.database import claims as claim_table
from backend.database import payments, seed
from backend.main import DecisionRequest, FailureRequest, SignoffRequest


def test_seed_and_start_are_repeatable():
    claims = api.list_claims()
    assert len(claims) == 25
    assert claims[0]["status"] == "waiting"
    first = api.start_claim("CLM-1001")
    resumed = api.start_claim("CLM-1001")
    assert first["attempts"] == resumed["attempts"] == 1


def test_clean_reseed_removes_workflow_state_and_is_repeatable():
    api.list_claims()
    api.start_claim("CLM-1001")
    api.record_decision(
        "CLM-1001",
        DecisionRequest(decision="approve", payout=500, rationale="Covered."),
    )
    api.pay_claim("CLM-1001")
    seed(api.engine, reset=True)
    seed(api.engine, reset=False)
    with api.engine.connect() as connection:
        rows = connection.execute(select(claim_table)).mappings().all()
        saved_payments = connection.execute(select(payments)).all()
    assert len(rows) == 25
    assert not saved_payments
    assert all(row["status"] == "waiting" for row in rows)
    assert all(row["decision"] is None and row["attempts"] == 0 for row in rows)


def test_decision_retry_and_different_decision():
    api.list_claims()
    api.start_claim("CLM-1001")
    decision = DecisionRequest(
        decision="approve", payout=500, rationale="Covered by section 10."
    )
    first = api.record_decision("CLM-1001", decision)
    repeated = api.record_decision("CLM-1001", decision)
    assert first == repeated
    with pytest.raises(api.HTTPException) as error:
        api.record_decision(
            "CLM-1001",
            DecisionRequest(decision="decline", payout=0, rationale="Different."),
        )
    assert error.value.status_code == 409


def test_signoff_records_handler_then_payment_happens_once(monkeypatch):
    post = Mock()
    monkeypatch.setattr(api.httpx, "post", post)
    api.list_claims()
    api.start_claim("CLM-1003")
    api.record_decision(
        "CLM-1003",
        DecisionRequest(decision="approve", payout=3750, rationale="Covered."),
    )
    with pytest.raises(api.HTTPException) as error:
        api.pay_claim("CLM-1003")
    assert error.value.status_code == 403
    tasks = BackgroundTasks()
    signed = api.signoff_claim(
        "CLM-1003",
        SignoffRequest(
            handler="Dana Whitfield", action="approve", approved_amount=2400
        ),
        tasks,
    )
    assert len(tasks.tasks) == 1
    first = api.pay_claim("CLM-1003")
    repeated = api.pay_claim("CLM-1003")
    assert signed["status"] == "in_progress"
    assert signed["approved_by"] == "Dana Whitfield"
    assert signed["approved_at"]
    assert first["payment"]["amount"] == repeated["payment"]["amount"] == 2400
    assert first["payment"]["approved_by"] == "Dana Whitfield"
    assert first["payment"]["paid_at"]
    with api.engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(payments)) == 1


def test_handler_can_reject_a_held_payout_without_payment():
    api.list_claims()
    api.start_claim("CLM-1003")
    api.record_decision(
        "CLM-1003",
        DecisionRequest(decision="approve", payout=3750, rationale="Covered."),
    )
    tasks = BackgroundTasks()
    rejected = api.signoff_claim(
        "CLM-1003",
        SignoffRequest(handler="Dana Whitfield", action="reject", approved_amount=0),
        tasks,
    )
    repeated = api.signoff_claim(
        "CLM-1003",
        SignoffRequest(handler="Dana Whitfield", action="reject", approved_amount=0),
        tasks,
    )
    assert rejected == repeated
    assert rejected["status"] == "decided"
    assert rejected["decision"]["handler_action"] == "reject"
    assert rejected["approved_by"] == "Dana Whitfield"
    assert not tasks.tasks
    with pytest.raises(api.HTTPException) as error:
        api.pay_claim("CLM-1003")
    assert error.value.status_code == 409
    with api.engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(payments)) == 0


def test_unavailable_agent_does_not_undo_saved_signoff(monkeypatch):
    api.list_claims()
    api.start_claim("CLM-1003")
    api.record_decision(
        "CLM-1003",
        DecisionRequest(decision="approve", payout=3750, rationale="Covered."),
    )
    tasks = BackgroundTasks()
    api.signoff_claim(
        "CLM-1003",
        SignoffRequest(
            handler="Dana Whitfield", action="approve", approved_amount=2400
        ),
        tasks,
    )

    def unavailable(*_args, **_kwargs):
        raise api.httpx.ConnectError("agent unavailable")

    monkeypatch.setattr(api.httpx, "post", unavailable)
    api._resume_agent("CLM-1003", "Dana Whitfield")
    saved = api.get_claim("CLM-1003")
    assert saved["status"] == "in_progress"
    assert saved["approved_by"] == "Dana Whitfield"
    assert saved["approved_at"]


def test_failed_claim_returns_to_queue():
    api.list_claims()
    api.start_claim("CLM-1001")
    result = api.fail_claim("CLM-1001", FailureRequest(error="model unavailable"))
    assert result["status"] == "waiting"
    assert result["attempts"] == 1
    assert result["error"] == "model unavailable"
