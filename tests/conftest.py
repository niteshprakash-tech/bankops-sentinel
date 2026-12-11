import os

import psycopg
import pytest

from bankops.db import init_schema, reset_data

TEST_DSN = os.environ.get("BANKOPS_TEST_DSN", "postgresql://postgres:postgres@localhost:5432/bankops_test")


@pytest.fixture(scope="session")
def _database():
    admin_dsn = TEST_DSN.rsplit("/", 1)[0] + "/postgres"
    name = TEST_DSN.rsplit("/", 1)[1]
    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            admin.execute(f'CREATE DATABASE "{name}"')
    with psycopg.connect(TEST_DSN, autocommit=True) as conn:
        init_schema(conn)
    yield


@pytest.fixture
def conn(_database):
    with psycopg.connect(TEST_DSN, autocommit=True) as c:
        reset_data(c)
        yield c
