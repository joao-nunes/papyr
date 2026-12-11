"""Run only as a nested test session by tests/test_migrations.py, never collected on its own
(its name doesn't match `test_*.py`). It prints which databases the session fixture used."""

from __future__ import annotations

from sqlalchemy import text

from dbtools import TestDatabase


def test_print_databases(test_database: TestDatabase) -> None:
    current = test_database.connection.execute(text("SELECT current_database()")).scalar_one()
    print(f"PROBE admin={test_database.admin_database} current={current}")
