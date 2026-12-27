import pytest


@pytest.fixture(autouse=True)
def disable_tracing(monkeypatch):
    """Never send test data to a developer's configured Langfuse project."""
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
