"""The test-database fixture (spec 001, "Test database").

It connects to the database PAPYR_TEST_DATABASE_URL names only to administer its own: under the
advisory lock for a new `papyr_test_<8 hex>` name, it creates that database, migrates it, hands
tests a connection, and at the end drops it and releases the lock. It never migrates or drops the
database the URL names, so pointing the URL at `papyr` can't change the real library. It is not
autouse: only tests that ask for it get it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from dbtools import ROOT, TestDatabase, connect, locked_database, random_name, server_url, url_for


def migrate(url: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ROOT / "alembic.ini"), "upgrade", "head"],
        cwd=ROOT,
        env={**os.environ, "PAPYR_DATABASE_URL": url},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode != 0:
        pytest.fail(f"Migrating the test database failed:\n{result.stderr}", pytrace=False)


@pytest.fixture(scope="session")
def test_database() -> Iterator[TestDatabase]:
    url = server_url()
    admin_database = str(make_url(url).database)
    with connect(url) as admin, locked_database(admin, random_name("papyr_test")) as name:
        own_url = url_for(url, name)
        migrate(own_url)
        engine = create_engine(own_url, poolclass=NullPool)
        try:
            with engine.connect() as connection:
                yield TestDatabase(name, admin_database, own_url, connection)
        finally:
            engine.dispose()
