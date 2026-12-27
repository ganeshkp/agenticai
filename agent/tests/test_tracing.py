import json
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langfuse import Langfuse
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from agent import main, tracing
from agent.tests.test_agent import StubModel
from backend.main import app


@pytest.fixture
def captured_traces(monkeypatch):
    public_key = f"pk-lf-test-{uuid4()}"
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", public_key)
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "test-secret")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://localhost:9999")
    exporter = InMemorySpanExporter()
    sdk = Langfuse(
        public_key=public_key,
        environment="test",
        tracer_provider=TracerProvider(),
        span_exporter=exporter,
    )
    monkeypatch.setattr(tracing, "client", lambda: sdk)
    monkeypatch.setattr(main, "backend", lambda: TestClient(app))
    yield exporter
    sdk.shutdown()


def test_trace_contains_agent_generations_tool_and_usage(captured_traces):
    replies = [
        AIMessage(
            content="",
            tool_calls=[{"name": "check_backend", "args": {}, "id": "1"}],
            response_metadata={"model_name": "test-model"},
            usage_metadata={"input_tokens": 20, "output_tokens": 5, "total_tokens": 25},
        ),
        AIMessage(content="The backend is up."),
    ]
    llm = StubModel(messages=iter(replies), metadata={"ls_model_name": "test-model"})
    result = main.run("CLM-1001", "test-thread", llm)
    spans = captured_traces.get_finished_spans()
    root = next(span for span in spans if span.parent is None)
    assert root.name == "run-undercover-agent"
    assert root.attributes["langfuse.observation.type"] == "agent"
    assert json.loads(root.attributes["langfuse.observation.input"]) == {
        "claim_id": "CLM-1001"
    }
    assert root.attributes["langfuse.observation.output"] == result
    assert len({span.context.trace_id for span in spans}) == 1
    for span in spans:
        assert span.attributes["session.id"] == "test-thread"
        assert span.attributes["langfuse.trace.metadata.claim_id"] == '"CLM-1001"'
        assert span.attributes["langfuse.environment"] == "test"
    generations = [
        span
        for span in spans
        if span.attributes.get("langfuse.observation.type") == "generation"
    ]
    assert len(generations) == 2
    assert generations[0].attributes["langfuse.observation.model.name"] == "test-model"
    assert (
        json.loads(generations[0].attributes["langfuse.observation.usage_details"])[
            "input"
        ]
        == 20
    )
    tool = next(span for span in spans if span.name == "check_backend")
    assert tool.attributes["langfuse.observation.type"] == "tool"
    assert tool.parent.span_id != root.context.span_id


def test_failed_run_is_recorded_and_flushed(captured_traces, monkeypatch):
    monkeypatch.setattr(main, "create_agent", Mock(side_effect=RuntimeError("failed")))
    with pytest.raises(RuntimeError, match="failed"):
        main.run("CLM-1001", "test-thread", StubModel(messages=iter([])))
    spans = captured_traces.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].status.status_code == StatusCode.ERROR


@pytest.mark.parametrize(
    "missing", ["LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"]
)
def test_missing_configuration_does_not_initialize_sdk(monkeypatch, missing):
    for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"):
        monkeypatch.setenv(name, "test")
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")
    monkeypatch.delenv(missing)
    sdk = Mock()
    monkeypatch.setattr(tracing, "client", sdk)
    with tracing.trace_run("CLM-1001", "test-thread") as (observation, callbacks):
        assert observation is None
        assert callbacks == []
    sdk.assert_not_called()


def test_disabled_tracing_does_not_initialize_sdk(monkeypatch):
    sdk = Mock()
    monkeypatch.setattr(tracing, "client", sdk)
    with tracing.trace_run("CLM-1001", "test-thread") as (observation, callbacks):
        assert observation is None
        assert callbacks == []
    sdk.assert_not_called()


def test_client_is_reused_and_honors_environment(monkeypatch):
    constructor = Mock()
    monkeypatch.setattr(tracing, "Langfuse", constructor)
    monkeypatch.setenv("LANGFUSE_TRACING_ENVIRONMENT", "staging")
    tracing.client.cache_clear()
    try:
        assert tracing.client() is tracing.client()
        constructor.assert_called_once_with(environment="staging")
    finally:
        tracing.client.cache_clear()
