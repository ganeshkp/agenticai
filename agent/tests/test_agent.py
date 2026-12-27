"""Tests for the claim agent's backend tools and graph routing."""

from unittest.mock import Mock

from langchain_core.messages import AIMessage, SystemMessage

from agent import main


class FakeResponse:
    """Small HTTP response for tool tests."""

    def raise_for_status(self):
        """Match the HTTP response interface."""

    def json(self):
        """Return the scripted payout."""
        return {"calculation": [], "payout": 325, "needs_sign_off": False}


class FakeClient:
    """Context-managed fake backend client."""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def post(self, path, json):
        assert path in ("/api/payout", "/api/claims/test/steps")
        if path == "/api/payout":
            assert json["paid_by_others"] == 25
        return FakeResponse()


def test_payout_tool_calls_backend(monkeypatch):
    monkeypatch.setattr(main, "backend", FakeClient)
    result = main.calculate_payout.invoke(
        {
            "policy_id": "POL-2001",
            "benefit": "baggage",
            "lines": [
                {
                    "description": "Suitcase",
                    "amount": 350,
                    "quantity": 1,
                    "kind": "expense",
                    "nights": 0,
                    "hours": 0,
                }
            ],
            "paid_by_others": 25,
        }
    )
    assert result["payout"] == 325


def test_model_name(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    assert main.model().model_name == "openai/gpt-6-luna"
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert main.model().model_name == "openrouter/free"


def test_agent_node_records_each_model_call():
    nodes = object.__new__(main.GraphNodes)
    nodes.model_with_tools = Mock()
    nodes.model_with_tools.invoke.return_value = AIMessage(content="reviewed")
    nodes.system = SystemMessage("system")
    monkeypatch = Mock()
    nodes._record_step = monkeypatch
    result = nodes.agent(
        {
            "claim_id": "test",
            "thread_id": "thread",
            "policy_id": "policy",
            "messages": [],
            "model_calls": 7,
        }
    )
    assert result["model_calls"] == 8
    assert result["messages"][0].content == "reviewed"


def test_existing_decision_is_reused_without_another_model_call():
    nodes = object.__new__(main.GraphNodes)
    result = nodes._decision(
        {
            "claim_id": "test",
            "thread_id": "thread",
            "policy_id": "policy",
            "messages": [],
            "model_calls": 4,
        },
        {"decision": "approve", "payout": 20, "rationale": "Covered."},
    )
    assert result.decision == "approve"
    assert result.payout == 20


def test_model_call_limit_routes_to_referral():
    nodes = object.__new__(main.GraphNodes)
    result = nodes._decision(
        {
            "claim_id": "test",
            "thread_id": "thread",
            "policy_id": "policy",
            "messages": [],
            "model_calls": 30,
        },
        None,
    )
    assert result.decision == "refer"
    assert result.payout == 0


def test_graph_routes_approval_and_signoff():
    state: main.ClaimState = {
        "claim_id": "test",
        "thread_id": "thread",
        "policy_id": "policy",
        "messages": [AIMessage(content="done")],
        "model_calls": 1,
    }
    assert main.GraphNodes.after_agent(state) == "decide"
    assert (
        main.GraphNodes.after_agent(
            {
                **state,
                "messages": [
                    AIMessage(
                        content="", tool_calls=[{"name": "x", "args": {}, "id": "1"}]
                    )
                ],
            }
        )
        == "tools"
    )
    assert main.GraphNodes.after_decide({**state, "decision": "decline"}) == "__end__"
    assert (
        main.GraphNodes.after_decide(
            {**state, "decision": "approve", "needs_sign_off": True}
        )
        == "approval"
    )
