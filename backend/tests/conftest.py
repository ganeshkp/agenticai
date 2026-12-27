"""Use an isolated in-memory database for every backend test."""

import pytest

from backend import main
from backend.database import make_engine


@pytest.fixture(autouse=True)
def isolated_database(monkeypatch):
    """Keep backend tests independent of local or hosted databases."""
    engine = make_engine("sqlite:///:memory:")
    monkeypatch.setattr(main, "engine", engine)
    yield
    engine.dispose()
