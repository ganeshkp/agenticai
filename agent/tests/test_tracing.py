"""Tests for claim-scoped Langfuse traces."""

from unittest.mock import Mock
from uuid import uuid4

import pytest
from langfuse import Langfuse
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agent import tracing


@pytest.fixture
def captured_traces(monkeypatch):
    """Capture traces locally without sending data to Langfuse Cloud."""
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
    yield exporter
    sdk.shutdown()


def test_claim_and_thread_share_session(captured_traces):
    with tracing.trace_run("CLM-1001", "claim-thread") as (observation, callbacks):
        assert observation is not None
        assert callbacks
        observation.update(output={"decision": "approve"})
    spans = captured_traces.get_finished_spans()
    assert spans
    assert {span.attributes["session.id"] for span in spans} == {
        "CLM-1001:claim-thread"
    }
    assert all(
        span.attributes["langfuse.trace.metadata.claim_id"] == '"CLM-1001"'
        for span in spans
    )


@pytest.mark.parametrize(
    "missing", ["LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"]
)
def test_missing_configuration_skips_tracing(monkeypatch, missing):
    for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"):
        monkeypatch.setenv(name, "test")
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")
    monkeypatch.delenv(missing)
    sdk = Mock()
    monkeypatch.setattr(tracing, "client", sdk)
    with tracing.trace_run("CLM-1001", "claim-thread") as (observation, callbacks):
        assert observation is None
        assert callbacks == []
    sdk.assert_not_called()


def test_disabled_tracing_skips_sdk(monkeypatch):
    sdk = Mock()
    monkeypatch.setattr(tracing, "client", sdk)
    with tracing.trace_run("CLM-1001", "claim-thread") as (observation, callbacks):
        assert observation is None
        assert callbacks == []
    sdk.assert_not_called()
