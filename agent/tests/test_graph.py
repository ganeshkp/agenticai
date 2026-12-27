"""Offline tests for the durable claim graph."""

import json
from collections.abc import Callable
from typing import Any, cast

import httpx
import pytest
from fastapi import BackgroundTasks
from fastapi.encoders import jsonable_encoder
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

import backend.main as backend_api
from agent import main


class ScriptedDecider:
    """Return one scripted structured decision."""

    def __init__(self, result):
        self.result = result

    def invoke(self, messages):
        return self.result


class ScriptedChat:
    """Return scripted model messages and decisions."""

    def __init__(self, messages, decision):
        self.messages = iter(messages)
        self.decision = decision

    def bind_tools(self, tools):
        return self

    def with_structured_output(self, schema):
        return ScriptedDecider(self.decision)

    def invoke(self, messages):
        return next(self.messages)


def invoke(method: Callable[..., Any], args: tuple[Any, ...]) -> httpx.Response:
    """Run one backend operation and encode its API response."""
    try:
        return httpx.Response(200, json=jsonable_encoder(method(*args)))
    except backend_api.HTTPException as error:
        return httpx.Response(error.status_code, json={"detail": error.detail})


def claim_route(path: str, method: str, body: dict) -> httpx.Response:
    """Dispatch a claim API call to the backend operation."""
    parts = path.removeprefix("/api/claims/").split("/")
    claim_id = parts[0]
    operation = parts[1] if len(parts) > 1 else "get"
    if method == "GET":
        selected = backend_api.get_claim, (claim_id,)
    elif operation == "start":
        selected = backend_api.start_claim, (claim_id,)
    elif operation == "steps":
        selected = backend_api.record_step, (claim_id, backend_api.StepRequest(**body))
    elif operation == "decision":
        selected = (
            backend_api.record_decision,
            (
                claim_id,
                backend_api.DecisionRequest(**body),
            ),
        )
    elif operation == "pay":
        selected = backend_api.pay_claim, (claim_id,)
    elif operation == "fail":
        selected = (
            backend_api.fail_claim,
            (
                claim_id,
                backend_api.FailureRequest(**body),
            ),
        )
    else:
        return httpx.Response(404)
    return invoke(*selected)


def dispatch(request: httpx.Request) -> httpx.Response:
    """Map one request to a backend operation."""
    path = request.url.path
    body: dict[str, Any] = json.loads(request.content) if request.content else {}
    response = None
    if path == "/api/payout":
        response = invoke(
            backend_api.calculate_payout, (backend_api.PayoutRequest(**body),)
        )
    elif path == "/api/claims" and request.method == "GET":
        response = invoke(backend_api.list_claims, ())
    elif path.startswith("/api/claims/"):
        response = claim_route(path, request.method, body)
    elif path.startswith("/api/policies/"):
        response = invoke(backend_api.get_policy, (path.rsplit("/", 1)[1],))
    elif path.startswith("/api/customers/"):
        response = invoke(backend_api.get_customer, (path.rsplit("/", 1)[1],))
    elif path == "/api/policy-wording":
        response = invoke(backend_api.get_policy_wording, ())
    return response or httpx.Response(404, json={"detail": "Not found"})


def backend_client() -> httpx.Client:
    """Create a synchronous in-process backend client."""
    return httpx.Client(
        transport=httpx.MockTransport(dispatch), base_url="http://backend"
    )


def test_approved_claim_runs_and_pays_once(monkeypatch):
    monkeypatch.setattr(main, "backend", backend_client)
    chat = ScriptedChat(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "calculate_payout",
                        "args": {
                            "policy_id": "POL-2001",
                            "benefit": "trip_delay",
                            "lines": [
                                {
                                    "description": "Taxi",
                                    "amount": 50,
                                    "quantity": 1,
                                    "kind": "expense",
                                    "nights": 0,
                                    "hours": 0,
                                }
                            ],
                            "paid_by_others": 0,
                        },
                        "id": "payout-call",
                    }
                ],
            ),
            AIMessage(content="The evidence is covered."),
        ],
        main.ClaimDecision(
            decision="approve", payout=50, rationale="Covered under section 10."
        ),
    )
    result = main.run("CLM-1001", llm=cast(BaseChatModel, chat), saver=InMemorySaver())
    claim = backend_api.get_claim("CLM-1001")
    assert result["decision"] == "approve"
    assert claim["status"] == "decided"
    assert claim["attempts"] == 1
    assert "Applying the payout rules." in claim["steps"]


def test_held_claim_resumes_after_signoff(monkeypatch):
    monkeypatch.setattr(main, "backend", backend_client)
    saver = InMemorySaver()
    chat = ScriptedChat(
        [AIMessage(content="The medical claim is covered.")],
        main.ClaimDecision(
            decision="approve", payout=3750, rationale="Covered under section 10."
        ),
    )
    paused = main.run("CLM-1003", llm=cast(BaseChatModel, chat), saver=saver)
    assert paused["__interrupt__"]
    assert backend_api.get_claim("CLM-1003")["status"] == "waiting_signoff"
    backend_api.signoff_claim(
        "CLM-1003",
        backend_api.SignoffRequest(
            handler="Dana Whitfield", action="approve", approved_amount=2400
        ),
        BackgroundTasks(),
    )
    resumed = main.run(
        "CLM-1003",
        llm=cast(BaseChatModel, chat),
        saver=saver,
        approved_by="Dana Whitfield",
    )
    claim = backend_api.get_claim("CLM-1003")
    assert resumed["approved_by"] == "Dana Whitfield"
    assert claim["status"] == "decided"
    assert claim["decision"]["handler_amount"] == 2400
    assert claim["attempts"] == 1
    assert backend_api.pay_claim("CLM-1003")["payment"]["amount"] == 2400


def test_model_error_returns_claim_for_fresh_attempt(monkeypatch):
    monkeypatch.setattr(main, "backend", backend_client)

    class FailingChat(ScriptedChat):
        def invoke(self, messages):
            raise RuntimeError("offline model")

    chat = FailingChat(
        [], main.ClaimDecision(decision="refer", payout=0, rationale="Review.")
    )
    saver = InMemorySaver()
    with pytest.raises(RuntimeError, match="offline model"):
        main.run("CLM-1001", llm=cast(BaseChatModel, chat), saver=saver)
    failed = backend_api.get_claim("CLM-1001")
    retried = backend_api.start_claim("CLM-1001")
    assert failed["status"] == "waiting"
    assert retried["attempts"] == 2


def test_payout_tool_error_is_returned_to_the_model(monkeypatch):
    monkeypatch.setattr(main, "backend", backend_client)

    class RefusalChat(ScriptedChat):
        def __init__(self):
            super().__init__(
                [],
                main.ClaimDecision(
                    decision="refer",
                    payout=0,
                    rationale="The tool could not verify it.",
                ),
            )
            self.calls = 0

        def invoke(self, messages):
            self.calls += 1
            if self.calls == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "calculate_payout",
                            "args": {
                                "policy_id": "MISSING",
                                "benefit": "baggage",
                                "lines": [],
                                "paid_by_others": 0,
                            },
                            "id": "missing-policy",
                        }
                    ],
                )
            assert messages[-1].type == "tool"
            assert "404" in messages[-1].content
            return AIMessage(content="I cannot verify the payout.")

    chat = RefusalChat()
    result = main.run("CLM-1001", llm=cast(BaseChatModel, chat), saver=InMemorySaver())
    assert result["decision"] == "refer"
    assert chat.calls == 2


def test_interrupted_graph_resumes_from_last_checkpoint(monkeypatch):
    monkeypatch.setattr(main, "backend", backend_client)
    saver = InMemorySaver()
    chat = ScriptedChat(
        [AIMessage(content="The claim is covered.")],
        main.ClaimDecision(
            decision="approve", payout=50, rationale="Covered under section 10."
        ),
    )
    graph = main.build_graph(cast(BaseChatModel, chat), saver)
    config: RunnableConfig = {"configurable": {"thread_id": "CLM-1001"}}
    graph.invoke(
        {
            "claim_id": "CLM-1001",
            "thread_id": "CLM-1001",
            "policy_id": "POL-2001",
            "messages": [],
            "model_calls": 0,
        },
        config,
        interrupt_before=["decide"],
        durability="sync",
    )
    result = main.run("CLM-1001", llm=cast(BaseChatModel, chat), saver=saver)
    claim = backend_api.get_claim("CLM-1001")
    assert result["decision"] == "approve"
    assert claim["attempts"] == 1
    assert claim["status"] == "decided"
