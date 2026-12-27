import os

import pytest

import backend.main as backend_api
from backend.database import make_engine

os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["LANGSMITH_TRACING_V2"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"


@pytest.fixture(autouse=True)
def disable_tracing(monkeypatch):
    """Never send test data to a developer's configured Langfuse project."""
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")


@pytest.fixture(autouse=True)
def isolated_backend(monkeypatch):
    """Keep agent tests on an in-memory SQLite database."""
    engine = make_engine("sqlite:///:memory:")
    monkeypatch.setattr(backend_api, "engine", engine)
    yield
    engine.dispose()
