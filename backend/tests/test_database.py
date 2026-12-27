"""Tests for database selection and connection limits."""

from sqlalchemy.pool import QueuePool, StaticPool

from backend.database import database_url, make_engine


def test_sqlite_memory_engine_is_shared_across_threads():
    engine = make_engine("sqlite:///:memory:")
    assert isinstance(engine.pool, StaticPool)
    engine.dispose()


def test_database_url_normalizes_postgres_driver(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/db")
    assert database_url() == "postgresql+psycopg://user:pass@host/db"


def test_missing_database_url_selects_local_sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert database_url().startswith("sqlite:///")


def test_postgres_pool_is_capped_at_four():
    engine = make_engine("postgresql+psycopg://user:pass@localhost/db")
    assert isinstance(engine.pool, QueuePool)
    assert engine.pool.size() == 4
    assert engine.pool._max_overflow == 0
    engine.dispose()
