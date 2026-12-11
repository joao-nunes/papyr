"""Drops test databases left behind by killed test sessions (`make clean-test-dbs`).

Safe while tests run (spec 001, "Test database"):

- only names matching PATTERN are considered, checked here in Python, not with SQL LIKE, where
  `_` is a wildcard;
- a database whose advisory lock is held belongs to a running test, so it is skipped;
- after locking, a database that has vanished meanwhile is skipped;
- the drop is a plain DROP DATABASE IF EXISTS, never WITH (FORCE), so PostgreSQL also refuses a
  database that has a connection; that is reported as skipped too.

It connects through PAPYR_TEST_DATABASE_URL, prints one line per database it drops or skips,
and exits 0 unless it can't reach the server.
"""

from __future__ import annotations

import os
import re
import sys

import psycopg
from psycopg import errors, sql
from sqlalchemy.engine import make_url

PATTERN = re.compile(r"^papyr_(test|guard)_[0-9a-f]{8}$")


def connect(url: str) -> psycopg.Connection[tuple[object, ...]]:
    parsed = make_url(url)
    return psycopg.connect(
        host=parsed.host,
        port=parsed.port,
        user=parsed.username,
        password=parsed.password,
        dbname=parsed.database,
        autocommit=True,
        connect_timeout=5,
    )


def exists(admin: psycopg.Connection[tuple[object, ...]], name: str) -> bool:
    row = admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
    return row is not None


def clean(admin: psycopg.Connection[tuple[object, ...]]) -> list[str]:
    """Drops every unused leftover and returns one report line per candidate."""
    names = [str(row[0]) for row in admin.execute("SELECT datname FROM pg_database").fetchall()]
    lines = []
    for name in sorted(names):
        if not PATTERN.match(name):
            continue
        row = admin.execute("SELECT pg_try_advisory_lock(hashtext(%s))", (name,)).fetchone()
        if row != (True,):
            lines.append(f"skipped {name} (in use by a running test)")
            continue
        try:
            if not exists(admin, name):
                lines.append(f"skipped {name} (already gone)")
                continue
            try:
                admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(name)))
            except errors.ObjectInUse:
                lines.append(f"skipped {name} (has a connection)")
                continue
            lines.append(f"dropped {name}")
        finally:
            admin.execute("SELECT pg_advisory_unlock(hashtext(%s))", (name,))
    return lines


def main() -> int:
    url = os.environ.get("PAPYR_TEST_DATABASE_URL")
    if not url:
        print("PAPYR_TEST_DATABASE_URL is not set; fill in .env (see .env.example).")
        return 2
    try:
        admin = connect(url)
    except psycopg.OperationalError as error:
        print(f"Can't reach PostgreSQL ({error}). Start the services with `make up`.")
        return 2
    with admin:
        lines = clean(admin)
    print("\n".join(lines) if lines else "nothing to drop")
    return 0


if __name__ == "__main__":
    sys.exit(main())
