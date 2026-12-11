"""Helpers for tests that create PostgreSQL databases of their own.

Every database a test creates gets a session-level advisory lock keyed on its name, taken before
CREATE DATABASE and released after DROP DATABASE, so `make clean-test-dbs` never drops it while
its creator runs (spec 001, "The advisory lock").
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from sqlalchemy import Connection
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
URL_VARIABLE = "PAPYR_TEST_DATABASE_URL"


def server_url() -> str:
    """The URL of the database tests use to create and drop their own."""
    url = os.environ.get(URL_VARIABLE)
    if not url:
        pytest.fail(
            f"{URL_VARIABLE} is not set. Copy .env.example to .env and fill it in, then run the "
            "tests through make (which reads .env) or with `uv run --env-file .env pytest`.",
            pytrace=False,
        )
    return url


def url_for(url: str, database: str) -> str:
    """The same server and credentials as `url`, naming another database."""
    return make_url(url).set(database=database).render_as_string(hide_password=False)


def connect(url: str, database: str | None = None) -> psycopg.Connection[tuple[object, ...]]:
    """An autocommit connection to `database` (default: the one `url` names)."""
    parsed = make_url(url)
    try:
        return psycopg.connect(
            host=parsed.host,
            port=parsed.port,
            user=parsed.username,
            password=parsed.password,
            dbname=database or parsed.database,
            autocommit=True,
            connect_timeout=5,
        )
    except psycopg.OperationalError as error:
        pytest.fail(
            f"Can't reach PostgreSQL ({error}). Start the services with `make up`.",
            pytrace=False,
        )


def random_name(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(4)}"


def lock(admin: psycopg.Connection[tuple[object, ...]], name: str) -> None:
    admin.execute("SELECT pg_advisory_lock(hashtext(%s))", (name,))


def unlock(admin: psycopg.Connection[tuple[object, ...]], name: str) -> None:
    admin.execute("SELECT pg_advisory_unlock(hashtext(%s))", (name,))


def create(admin: psycopg.Connection[tuple[object, ...]], name: str) -> None:
    admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))


def drop(admin: psycopg.Connection[tuple[object, ...]], name: str) -> None:
    admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(name)))


def exists(admin: psycopg.Connection[tuple[object, ...]], name: str) -> bool:
    row = admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
    return row is not None


@contextmanager
def locked_database(admin: psycopg.Connection[tuple[object, ...]], name: str) -> Iterator[str]:
    """Creates `name` under its advisory lock, and drops it, then unlocks, on the way out."""
    lock(admin, name)
    try:
        create(admin, name)
        try:
            yield name
        finally:
            drop(admin, name)
    finally:
        unlock(admin, name)


@dataclass(frozen=True)
class TestDatabase:
    """What the session fixture hands tests: its database, and the one its admin connection used."""

    __test__ = False  # not a test class, despite the name

    name: str
    admin_database: str
    url: str
    connection: Connection
