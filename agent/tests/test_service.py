"""Tests for the agent service and command-line entry point."""

import sys
from unittest.mock import Mock

import httpx
from fastapi.encoders import jsonable_encoder

import backend.main as backend_api
from agent import main, service
from agent.__main__ import main as cli_main


def test_service_routes_start_resume_and_health(monkeypatch):
    run = Mock(return_value={"decision": "approve"})
    monkeypatch.setattr(service, "run", run)
    result = service.run_claim(
        service.ClaimRequest(claim_id="CLM-1001", thread_id="thread")
    )
    resumed = service.resume_claim(
        service.ResumeRequest(claim_id="CLM-1003", handler="Dana Whitfield")
    )
    assert result["decision"] == resumed["decision"] == "approve"
    run.assert_any_call("CLM-1001", "thread")
    run.assert_any_call("CLM-1003", approved_by="Dana Whitfield")
    assert service.health() == {"status": "ok"}


def test_cli_runs_one_claim(monkeypatch, capsys):
    run = Mock(return_value={"decision": "approve"})
    monkeypatch.setattr("agent.__main__.run", run)
    monkeypatch.setattr(sys, "argv", ["agent", "CLM-1001"])
    cli_main()
    run.assert_called_once_with("CLM-1001")
    assert "approve" in capsys.readouterr().out


def test_cli_runs_queue(monkeypatch, capsys):
    run_queue = Mock(return_value=[])
    monkeypatch.setattr("agent.__main__.run_queue", run_queue)
    monkeypatch.setattr(sys, "argv", ["agent", "--limit", "3"])
    cli_main()
    run_queue.assert_called_once_with(3)
    assert "[]" in capsys.readouterr().out


def test_queue_resumes_in_progress_claims_before_waiting(monkeypatch):
    events = []

    def dispatch(_request):
        return httpx.Response(200, json=jsonable_encoder(backend_api.list_claims()))

    monkeypatch.setattr(
        main,
        "backend",
        lambda: httpx.Client(
            transport=httpx.MockTransport(dispatch), base_url="http://backend"
        ),
    )
    monkeypatch.setattr(
        main, "run", lambda claim_id, **_kwargs: events.append(claim_id)
    )
    backend_api.start_claim("CLM-1001")
    main.resume_pending()
    assert events == ["CLM-1001"]


def test_queue_run_resumes_before_working_waiting_claims(monkeypatch):
    events = []
    monkeypatch.setattr(main, "resume_pending", lambda: events.append("resume"))

    def dispatch(_request):
        claims = [
            {"claim_id": "CLM-1001", "status": "waiting"},
            {"claim_id": "CLM-1002", "status": "waiting"},
        ]
        return httpx.Response(200, json=claims)

    monkeypatch.setattr(
        main,
        "backend",
        lambda: httpx.Client(
            transport=httpx.MockTransport(dispatch), base_url="http://backend"
        ),
    )
    monkeypatch.setattr(
        main, "run", lambda claim_id: events.append(claim_id) or {"claim_id": claim_id}
    )
    main.run_queue(limit=2)
    assert events == ["resume", "CLM-1001", "CLM-1002"]
