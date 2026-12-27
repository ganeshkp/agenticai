"""Exercise the lab's actual graph without a model or a database connection."""

import json
from pathlib import Path
from typing import Annotated, Literal, TypedDict

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt


@tool
def calculate_payout() -> float:
    """Stand in for the lab's payout tool."""
    return 0.0


@pytest.fixture
def lab():
    notebook = Path(__file__).resolve().parents[2] / "labs/week2day3.ipynb"
    cells = {
        cell["id"]: "".join(cell["source"])
        for cell in json.loads(notebook.read_text())["cells"]
    }
    decisions = []
    payments = []
    conversations = []

    def agent(state):
        conversations.append(state["messages"])
        return {"messages": [AIMessage(content="Scripted claim assessment.")]}

    def decide(state):
        decision, payout = decisions.pop(0)
        return {"decision": decision, "payout": payout, "rationale": "Test decision."}

    def pay(state):
        payments.append((state["payout"], state.get("approved_by")))

    namespace = {
        "Annotated": Annotated,
        "Literal": Literal,
        "TypedDict": TypedDict,
        "HumanMessage": HumanMessage,
        "Command": Command,
        "interrupt": interrupt,
        "StateGraph": StateGraph,
        "START": START,
        "END": END,
        "add_messages": add_messages,
        "ToolNode": ToolNode,
        "calculate_payout": calculate_payout,
        "APPROVAL_LIMIT": 1000,
        "checkpointer": InMemorySaver(),
        "agent": agent,
        "decide": decide,
        "pay": pay,
    }
    # Load only state, approval, routing and graph assembly; never notebook setup.
    for prefix in (
        "class ClaimState(",
        "def approval(",
        "def after_agent(",
        "builder = StateGraph(",
    ):
        source = next(s for s in cells.values() if s.startswith(prefix))
        exec(compile(source, str(notebook), "exec"), namespace)  # noqa: S102
    return namespace, decisions, payments, conversations, cells["74bbd897"]


def start(lab, decision="approve", payout=3750):
    namespace, decisions, _, _, _ = lab
    decisions.append((decision, payout))
    config = {"configurable": {"thread_id": "test-claim"}}
    result = namespace["graph"].invoke(
        {"claim_id": "test-claim", "messages": [HumanMessage(content="Claim details")]},
        config,
        durability="sync",
    )
    return config, result


@pytest.mark.parametrize("explicit", [False, True])
def test_approval_supports_old_and_new_commands(lab, explicit):
    namespace, _, payments, _, _ = lab
    config, result = start(lab)
    assert result["__interrupt__"]
    assert payments == []
    answer: dict[str, str | bool] = {"handler": "Dana Whitfield"}
    if explicit:
        answer.update(approved=True, note="")
    result = namespace["graph"].invoke(
        Command(resume=answer), config, durability="sync"
    )
    assert result["approved_by"] == "Dana Whitfield"
    assert payments == [(3750, "Dana Whitfield")]
    assert namespace["graph"].get_state(config).next == ()


def test_rejection_reconsiders_and_waits_for_new_approval(lab):
    namespace, decisions, payments, conversations, graph_source = lab
    config, _ = start(lab)
    for payout in (2500, 2000):
        # Rebuilding the graph must still resume the saved, interrupted thread.
        exec(graph_source, namespace)  # noqa: S102
        decisions.append(("approve", payout))
        result = namespace["graph"].invoke(
            Command(
                resume={
                    "handler": "Dana Whitfield",
                    "approved": False,
                    "note": "Check the item limits.",
                }
            ),
            config,
            durability="sync",
        )
        assert payments == []
        assert result["__interrupt__"][0].value["payout"] == payout
        assert "Check the item limits." in conversations[-1][-1].content
        assert "Dana Whitfield" in conversations[-1][-1].content
        assert conversations[-1][0].content == "Claim details"
    namespace["graph"].invoke(
        Command(resume={"handler": "Priya Raman", "approved": True, "note": ""}),
        config,
        durability="sync",
    )
    assert payments == [(2000, "Priya Raman")]


@pytest.mark.parametrize(
    ("decision", "payout", "expected_payments"),
    [("approve", 1000, [(1000, None)]), ("decline", 0, []), ("refer", 0, [])],
)
@pytest.mark.parametrize("after_rejection", [False, True])
def test_other_decisions_keep_existing_routing(
    lab, decision, payout, expected_payments, after_rejection
):
    namespace, decisions, payments, _, _ = lab
    if after_rejection:
        config, _ = start(lab)
        decisions.append((decision, payout))
        result = namespace["graph"].invoke(
            Command(
                resume={
                    "handler": "Dana Whitfield",
                    "approved": False,
                    "note": "Review coverage and the payout.",
                }
            ),
            config,
            durability="sync",
        )
    else:
        config, result = start(lab, decision, payout)
    assert result["decision"] == decision
    assert payments == expected_payments
    assert not result.get("__interrupt__")
    assert namespace["graph"].get_state(config).next == ()
