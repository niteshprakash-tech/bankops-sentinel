"""Database connection and schema helpers."""

from __future__ import annotations

import os
from importlib import resources

import psycopg

DEFAULT_DSN = "postgresql://postgres:postgres@localhost:5432/bankops"


def get_dsn() -> str:
    """Connection string from BANKOPS_DSN, falling back to a local default."""
    return os.environ.get("BANKOPS_DSN", DEFAULT_DSN)


def connect(dsn: str | None = None) -> psycopg.Connection:
    return psycopg.connect(dsn or get_dsn(), autocommit=True)


def init_schema(conn: psycopg.Connection) -> None:
    """Create all tables and indexes (safe to run more than once)."""
    sql = resources.files("bankops").joinpath("schema.sql").read_text()
    conn.execute(sql)


def reset_data(conn: psycopg.Connection) -> None:
    """Empty every table. Used by the seed command and the tests."""
    conn.execute(
        "TRUNCATE ledger_entries, transfers, settlement_batches, accounts, "
        "ops_incidents RESTART IDENTITY CASCADE"
    )
