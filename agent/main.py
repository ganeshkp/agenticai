"""The UnderCover claim agent and durable LangGraph workflow."""

from __future__ import annotations

import json
import os
from functools import cache
from typing import Annotated, Literal, NotRequired, TypedDict, cast

import httpx
from dotenv import load_dotenv
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt
from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field, SecretStr

from agent.tracing import trace_run
from backend.payout import Benefit, Line, Payout

_ConnectionPool = ConnectionPool
load_dotenv()
BACKEND_URL = os.getenv("UNDERCOVER_BACKEND", "http://127.0.0.1:8000")
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "openai/gpt-6-luna"
MAX_MODEL_CALLS = 30
INSTRUCTIONS = """You are a claims handler at UnderCover Travel Insurance.
Decide the claim using its policy record and the policy wording.

Choose approve when covered and required documents are attached, decline when
the wording excludes it, and refer when a document is missing, evidence conflicts
or the wording does not settle the question. For an approval, use the payout tool
with section 10 and use its result exactly. Give two or three sentences of reasons
and cite the relevant policy section. Never pay a claim; the workflow pays it.
"""


class ClaimState(TypedDict):
    """State saved by the graph for one claim."""

    messages: Annotated[list, add_messages]
    claim_id: str
    thread_id: str
    policy_id: str
    decision: NotRequired[str]
    payout: NotRequired[float]
    rationale: NotRequired[str]
    needs_sign_off: NotRequired[bool]
    approved_by: NotRequired[str]
    model_calls: int


class ClaimDecision(BaseModel):
    """The agent's final decision on one claim."""

    rationale: str = Field(description="Two or three sentences with the policy section")
    decision: Literal["approve", "decline", "refer"]
    payout: float = Field(
        description="Payout in US dollars, or zero for decline or refer"
    )


def backend() -> httpx.Client:
    """Return a client for the UnderCover backend."""
    return httpx.Client(base_url=BACKEND_URL, timeout=10)


@tool(parse_docstring=True)
def calculate_payout(
    policy_id: str,
    benefit: Benefit,
    lines: list[Line],
    paid_by_others: float,
) -> Payout:
    """Work out the payout using UnderCover's backend rules.

    Args:
        policy_id: The customer's policy id
        benefit: The benefit the claim is paid under
        lines: Covered items and expenses, leaving excluded items out
        paid_by_others: Amount another party paid or refunded for the same loss
    """
    with backend() as client:
        response = client.post(
            "/api/payout",
            json={
                "policy_id": policy_id,
                "benefit": benefit,
                "lines": [line.model_dump() for line in lines],
                "paid_by_others": paid_by_others,
            },
        )
    response.raise_for_status()
    return response.json()


def model() -> ChatOpenAI:
    """Return the configured OpenRouter model."""
    name = os.getenv("MODEL_NAME")
    return ChatOpenAI(
        model=name or DEFAULT_MODEL,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if name else "low",
        timeout=120,
        max_retries=5,
    )


def _checkpointer():
    """Use Postgres checkpoints when configured, and memory for offline runs."""
    url = os.getenv("DATABASE_URL")
    if not url:
        return InMemorySaver()
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql://", 1)
    pool = cast(
        _ConnectionPool[Connection[DictRow]],
        ConnectionPool(
            url,
            min_size=1,
            max_size=4,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
                "options": "-c search_path=undercover",
            },
        ),
    )
    with pool.connection() as connection:
        connection.execute("CREATE SCHEMA IF NOT EXISTS undercover")
    saver = PostgresSaver(pool)
    saver.setup()
    return saver


@cache
def checkpointer():
    """Return one process-wide graph checkpointer."""
    return _checkpointer()


class GraphNodes:
    """Claim graph nodes and routing functions with their dependencies."""

    def __init__(self, chat: BaseChatModel) -> None:
        with backend() as client:
            wording = client.get("/api/policy-wording")
            wording.raise_for_status()
        self.system = SystemMessage(f"{INSTRUCTIONS}\n{wording.json()['text']}")
        self.model_with_tools = chat.bind_tools([calculate_payout])
        self.decider = chat.with_structured_output(ClaimDecision)
        self.tool_node = ToolNode([calculate_payout], handle_tool_errors=True)

    @staticmethod
    def _record_step(claim_id: str, text: str) -> None:
        """Save one user-visible workflow step through the backend."""
        with backend() as client:
            response = client.post(f"/api/claims/{claim_id}/steps", json={"text": text})
        response.raise_for_status()

    def agent(self, state: ClaimState) -> dict:
        """Call the model with the conversation so far."""
        self._record_step(state["claim_id"], "Reviewing the claim and policy.")
        reply = self.model_with_tools.invoke([self.system, *state["messages"]])
        return {"messages": [reply], "model_calls": state.get("model_calls", 0) + 1}

    def tools(self, state: ClaimState) -> dict:
        """Run the payout tools requested by the model."""
        self._record_step(state["claim_id"], "Applying the payout rules.")
        return self.tool_node.invoke(state)

    def decide(self, state: ClaimState) -> dict:
        """Record the structured decision returned by the model."""
        self._record_step(state["claim_id"], "Recording the claim decision.")
        with backend() as client:
            current = client.get(f"/api/claims/{state['claim_id']}")
            current.raise_for_status()
            existing = current.json().get("decision")
            result = self._decision(state, existing)
            response = client.post(
                f"/api/claims/{state['claim_id']}/decision",
                json=result.model_dump(),
            )
            response.raise_for_status()
            needs_sign_off = response.json()["status"] == "waiting_signoff"
        return {
            "decision": result.decision,
            "payout": result.payout,
            "rationale": result.rationale,
            "needs_sign_off": needs_sign_off,
            "model_calls": state.get("model_calls", 0) + (1 if existing is None else 0),
        }

    def _decision(self, state: ClaimState, existing: dict | None) -> ClaimDecision:
        """Reuse a stored decision or ask the model once for a decision."""
        if existing is not None:
            return ClaimDecision(**existing)
        if state.get("model_calls", 0) >= MAX_MODEL_CALLS:
            return ClaimDecision(
                decision="refer",
                payout=0,
                rationale=(
                    "The claim needs a handler because the review reached "
                    "its model call limit."
                ),
            )
        return ClaimDecision.model_validate(
            self.decider.invoke(
                [
                    self.system,
                    *state["messages"],
                    HumanMessage("Record your decision now."),
                ]
            )
        )

    def approval(self, state: ClaimState) -> dict:
        """Wait for a handler to sign off an over-limit payout."""
        self._record_step(state["claim_id"], "Waiting for handler sign-off.")
        answer = interrupt(
            {
                "claim_id": state["claim_id"],
                "payout": state.get("payout", 0),
                "rationale": state.get("rationale", ""),
            }
        )
        return {
            "approved_by": answer["handler"],
            "payout": answer["approved_amount"],
            "handler_action": "approve",
        }

    def pay(self, state: ClaimState) -> dict:
        """Ask the backend to pay the approved claim once."""
        self._record_step(state["claim_id"], "Paying the approved claim.")
        with backend() as client:
            response = client.post(f"/api/claims/{state['claim_id']}/pay")
        response.raise_for_status()
        return {}

    @staticmethod
    def after_agent(state: ClaimState) -> str:
        """Run requested tools, then finish the decision."""
        if state.get("model_calls", 0) >= MAX_MODEL_CALLS:
            return "decide"
        return "tools" if state["messages"][-1].tool_calls else "decide"

    @staticmethod
    def after_decide(state: ClaimState) -> str:
        """Route approvals through sign-off when the payout needs it."""
        if state.get("decision") != "approve":
            return END
        return "approval" if state.get("needs_sign_off", False) else "pay"


def build_graph(llm: BaseChatModel | None = None, saver=None):
    """Build the claim graph with a replaceable model and checkpointer."""
    nodes = GraphNodes(llm or model())
    builder = StateGraph(ClaimState)
    for name, function in (
        ("agent", nodes.agent),
        ("tools", nodes.tools),
        ("decide", nodes.decide),
        ("approval", nodes.approval),
        ("pay", nodes.pay),
    ):
        builder.add_node(name, function)
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", nodes.after_agent, ["tools", "decide"])
    builder.add_edge("tools", "agent")
    builder.add_conditional_edges(
        "decide", nodes.after_decide, ["approval", "pay", END]
    )
    builder.add_edge("approval", "pay")
    builder.add_edge("pay", END)
    return builder.compile(checkpointer=saver or checkpointer())


def _prompt(claim_id: str) -> tuple[dict, str]:
    """Load the claim and policy through the backend API."""
    with backend() as client:
        response = client.get(f"/api/claims/{claim_id}")
        response.raise_for_status()
        claim = response.json()
        policy_response = client.get(f"/api/policies/{claim['policy_id']}")
        policy_response.raise_for_status()
        customer_response = client.get(f"/api/customers/{claim['customer_id']}")
        customer_response.raise_for_status()
    prompt = (
        "# Policy record\n\n"
        + json.dumps(policy_response.json(), indent=2)
        + "\n\n# Customer and claim history\n\n"
        + json.dumps(customer_response.json(), indent=2)
        + "\n\n# Claim\n\n"
        + json.dumps(claim, indent=2)
    )
    return claim, prompt


def run(
    claim_id: str,
    thread_id: str | None = None,
    llm: BaseChatModel | None = None,
    saver=None,
    approved_by: str | None = None,
) -> dict:
    """Run or resume one claim and return its workflow state."""
    thread = thread_id or claim_id
    claim, prompt = _prompt(claim_id)
    with backend() as client:
        current = client.post(f"/api/claims/{claim_id}/start")
        current.raise_for_status()
        current_claim = current.json()
    try:
        graph = build_graph(llm, saver)
        with trace_run(claim_id, thread) as (observation, callbacks):
            config: RunnableConfig = {
                "configurable": {"thread_id": thread},
                "callbacks": callbacks,
            }
            state = graph.get_state(config)
            if state.values and state.next:
                if approved_by:
                    result = graph.invoke(
                        Command(
                            resume={
                                "handler": approved_by,
                                "approved_amount": claim["decision"].get(
                                    "handler_amount"
                                ),
                            }
                        ),
                        config,
                        durability="sync",
                    )
                else:
                    result = graph.invoke(None, config, durability="sync")
            elif claim["decision"]:
                if (
                    claim["decision"]["decision"] == "approve"
                    and current_claim["status"] == "in_progress"
                ):
                    with backend() as client:
                        payment = client.post(f"/api/claims/{claim_id}/pay")
                    payment.raise_for_status()
                result = {**claim["decision"], "claim_id": claim_id}
            else:
                result = graph.invoke(
                    {
                        "claim_id": claim_id,
                        "thread_id": thread,
                        "policy_id": claim["policy_id"],
                        "messages": [HumanMessage(prompt)],
                        "model_calls": 0,
                    },
                    config,
                    durability="sync",
                )
            if observation is not None:
                observation.update(
                    output={
                        "decision": result.get("decision"),
                        "payout": result.get("payout"),
                    }
                )
            return result
    except Exception as error:
        with backend() as client:
            client.post(f"/api/claims/{claim_id}/fail", json={"error": str(error)})
        raise


def resume_pending() -> None:
    """Resume claims already in progress or waiting for a saved sign-off."""
    with backend() as client:
        response = client.get("/api/claims")
        response.raise_for_status()
        pending = [c for c in response.json() if c["status"] == "in_progress"]
    for claim in pending:
        run(
            claim["claim_id"],
            approved_by=claim["approved_by"],
        )


def run_queue(limit: int = 5) -> list[dict]:
    """Resume unfinished work, then work waiting claims in queue order."""
    resume_pending()
    with backend() as client:
        response = client.get("/api/claims")
        response.raise_for_status()
        waiting = [c for c in response.json() if c["status"] == "waiting"][:limit]
    results = []
    for claim in waiting:
        try:
            results.append(run(claim["claim_id"]))
        except Exception as error:
            results.append({"claim_id": claim["claim_id"], "error": str(error)})
    return results
