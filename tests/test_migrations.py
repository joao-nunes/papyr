"""AC3: migrations run on a real PostgreSQL database, and tests never touch the real one.

Nested test sessions run as `sys.executable -m pytest`, with the URL in the subprocess's own
environment and never through make, whose `-include .env` would override it.
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys

import pytest
from sqlalchemy import text

from dbtools import (
    ROOT,
    URL_VARIABLE,
    TestDatabase,
    connect,
    create,
    drop,
    exists,
    lock,
    locked_database,
    random_name,
    server_url,
    unlock,
    url_for,
)

PROBE = ROOT / "tests" / "probes" / "probe_session.py"
VECTOR = "SELECT extname FROM pg_extension WHERE extname = 'vector'"


def nested_session(url: str | None) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key != URL_VARIABLE}
    if url is not None:
        env[URL_VARIABLE] = url
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-s", "-q", "-p", "no:cacheprovider", str(PROBE)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def probe_output(result: subprocess.CompletedProcess[str]) -> tuple[str, str]:
    match = re.search(r"^PROBE admin=(\S+) current=(\S+)$", result.stdout, re.MULTILINE)
    assert match, result.stdout + result.stderr
    return match.group(1), match.group(2)


def alembic(url: str, *args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ROOT / "alembic.ini"), *args],
        cwd=ROOT,
        env={**os.environ, "PAPYR_DATABASE_URL": url},
        capture_output=True,
        check=True,
        timeout=120,
    )


def clean_test_dbs() -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["make", "--no-print-directory", "clean-test-dbs", f"PYTHON={sys.executable}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_fixture_database_has_the_vector_extension(test_database: TestDatabase) -> None:
    rows = test_database.connection.execute(text(VECTOR)).all()
    assert [tuple(row) for row in rows] == [("vector",)]


def test_migrations_downgrade_and_upgrade_again() -> None:
    url = server_url()
    with connect(url) as admin, locked_database(admin, random_name("papyr_test")) as name:
        alembic(url_for(url, name), "upgrade", "head")
        with connect(url, name) as db:
            assert db.execute(VECTOR).fetchall() == [("vector",)]
            alembic(url_for(url, name), "downgrade", "base")
            assert db.execute(VECTOR).fetchall() == []
            alembic(url_for(url, name), "upgrade", "head")
            assert db.execute(VECTOR).fetchall() == [("vector",)]


def test_session_pointed_at_another_database_leaves_it_untouched() -> None:
    url = server_url()
    with connect(url) as admin, locked_database(admin, random_name("papyr_guard")) as stand_in:
        with connect(url, stand_in) as db:
            db.execute("CREATE TABLE sentinel (id int)")
        result = nested_session(url_for(url, stand_in))
        assert result.returncode == 0, result.stdout + result.stderr
        assert probe_output(result)[0] == stand_in
        assert exists(admin, stand_in)
        with connect(url, stand_in) as db:
            tables = db.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
            ).fetchall()
        assert tables == [("sentinel",)]


def test_session_drops_the_database_it_created() -> None:
    url = server_url()
    result = nested_session(url)
    assert result.returncode == 0, result.stdout + result.stderr
    created = probe_output(result)[1]
    assert re.fullmatch(r"papyr_test_[0-9a-f]{8}", created)
    with connect(url) as admin:
        assert not exists(admin, created)


def test_clean_up_drops_leftovers_only(test_database: TestDatabase) -> None:
    url = server_url()
    leftovers = [random_name("papyr_test"), random_name("papyr_guard")]
    # Outside the pattern, but matched by an unescaped LIKE 'papyr_test_%' and by M9.
    sentinel = "papyrxtestx" + secrets.token_hex(4)  # no separator before the hex
    with connect(url) as admin:
        for name in [*leftovers, sentinel]:
            create(admin, name)  # unlocked on purpose: they stand in for a killed session's
        try:
            result = clean_test_dbs()
            assert result.returncode == 0, result.stdout + result.stderr
            assert [exists(admin, name) for name in leftovers] == [False, False]
            assert exists(admin, sentinel)
            assert exists(admin, test_database.name)
        finally:
            for name in [*leftovers, sentinel]:
                drop(admin, name)


def test_clean_up_skips_a_locked_database_with_no_connection() -> None:
    url = server_url()
    name = random_name("papyr_test")
    with connect(url) as admin, connect(url) as holder:
        create(admin, name)
        lock(holder, name)
        try:
            result = clean_test_dbs()
            assert result.returncode == 0, result.stdout + result.stderr
            assert exists(admin, name)
            assert re.search(rf"^skipped {name}\b", result.stdout, re.MULTILINE), result.stdout
        finally:
            unlock(holder, name)
            drop(admin, name)


def test_fixture_holds_its_database_lock(test_database: TestDatabase) -> None:
    with connect(server_url()) as other:
        row = other.execute(
            "SELECT pg_try_advisory_lock(hashtext(%s))", (test_database.name,)
        ).fetchone()
    assert row == (False,)


@pytest.mark.parametrize(
    ("url", "words"),
    [
        pytest.param(
            "postgresql+psycopg://papyr:x@127.0.0.1:1/postgres", "make up", id="unreachable"
        ),
        pytest.param(None, ".env", id="url unset"),
    ],
)
def test_session_fails_without_a_database(url: str | None, words: str) -> None:
    result = nested_session(url)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert words in output
    assert "skipped" not in output
