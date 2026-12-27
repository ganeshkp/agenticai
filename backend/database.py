"""Shared SQLite and Postgres persistence for UnderCover."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from sqlalchemy import (
    JSON,
    Column,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    create_engine,
    select,
)
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[1]
metadata = MetaData()
claims = Table(
    "claims",
    metadata,
    Column("claim_id", String, primary_key=True),
    Column("policy_id", String, nullable=False),
    Column("customer_id", String, nullable=False),
    Column("claim_data", JSON, nullable=False),
    Column("status", String, nullable=False, default="waiting"),
    Column("attempts", Integer, nullable=False, default=0),
    Column("decision", JSON),
    Column("steps", JSON, nullable=False, default=list),
    Column("approved_by", String),
    Column("approved_at", String),
    Column("error", String),
)
policies = Table(
    "policies",
    metadata,
    Column("policy_id", String, primary_key=True),
    Column("policy_data", JSON, nullable=False),
)
customers = Table(
    "customers",
    metadata,
    Column("customer_id", String, primary_key=True),
    Column("customer_data", JSON, nullable=False),
)
payments = Table(
    "payments",
    metadata,
    Column("claim_id", String, primary_key=True),
    Column("amount", Numeric(12, 2), nullable=False),
    Column("approved_by", String),
    Column("paid_at", String, nullable=False),
)


def database_url() -> str:
    """Return the configured database URL or the local SQLite database."""
    url = os.getenv("DATABASE_URL")
    if not url:
        return f"sqlite:///{ROOT / 'data' / 'undercover.db'}"
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    return url


def make_engine(url: str | None = None) -> Engine:
    """Create a database engine with a four-connection Postgres pool."""
    selected = url or database_url()
    if selected.startswith("sqlite"):
        options: dict[str, Any] = {"connect_args": {"check_same_thread": False}}
        if ":memory:" in selected:
            options["poolclass"] = StaticPool
        return create_engine(selected, **options)
    return create_engine(
        selected,
        pool_size=4,
        max_overflow=0,
        connect_args={"options": "-c search_path=undercover"},
    )


def create_tables(engine: Engine) -> None:
    """Create application tables in the selected database."""
    if engine.dialect.name == "postgresql":
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS undercover")
    metadata.create_all(engine)


def seed(engine: Engine, reset: bool = True) -> None:
    """Load the product's claims, policies and customers from data files."""
    create_tables(engine)
    with engine.begin() as connection:
        if reset:
            connection.execute(payments.delete())
            connection.execute(claims.delete())
            connection.execute(policies.delete())
            connection.execute(customers.delete())
        existing = connection.execute(select(claims.c.claim_id).limit(1)).first()
        if existing:
            return
        claim_rows = json.loads((ROOT / "data/claims.json").read_text(encoding="utf-8"))
        for claim in claim_rows:
            connection.execute(
                claims.insert().values(
                    claim_id=claim["claim_id"],
                    policy_id=claim["policy_id"],
                    customer_id=claim["customer_id"],
                    claim_data=claim,
                    status="waiting",
                    attempts=0,
                )
            )
        for item in json.loads(
            (ROOT / "data/policies.json").read_text(encoding="utf-8")
        ):
            connection.execute(
                policies.insert().values(policy_id=item["policy_id"], policy_data=item)
            )
        for item in json.loads(
            (ROOT / "data/customers.json").read_text(encoding="utf-8")
        ):
            connection.execute(
                customers.insert().values(
                    customer_id=item["customer_id"], customer_data=item
                )
            )


def get_engine() -> Engine:
    """Return the process-wide engine."""
    return make_engine()
