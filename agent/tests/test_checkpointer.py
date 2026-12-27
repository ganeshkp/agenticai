"""Tests for offline and Postgres checkpoint configuration."""

from unittest.mock import MagicMock, Mock

from langgraph.checkpoint.memory import InMemorySaver
from psycopg.rows import dict_row

from agent import main


def test_missing_database_url_uses_memory(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    main.checkpointer.cache_clear()
    try:
        assert isinstance(main.checkpointer(), InMemorySaver)
    finally:
        main.checkpointer.cache_clear()


def test_postgres_checkpointer_uses_undercover_search_path(monkeypatch):
    connection = Mock()
    pool = MagicMock()
    pool.connection.return_value.__enter__.return_value = connection
    saver = Mock()
    make_pool = Mock(return_value=pool)
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql://user:pass@db.example.test:5432/postgres"
    )
    monkeypatch.setattr(main, "ConnectionPool", make_pool)
    make_saver = Mock(return_value=saver)
    monkeypatch.setattr(main, "PostgresSaver", make_saver)
    assert main._checkpointer() is saver
    make_pool.assert_called_once_with(
        "postgresql://user:pass@db.example.test:5432/postgres",
        min_size=1,
        max_size=4,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": "-c search_path=undercover",
        },
    )
    connection.execute.assert_called_once_with("CREATE SCHEMA IF NOT EXISTS undercover")
    make_saver.assert_called_once_with(pool)
    saver.setup.assert_called_once_with()
