"""Alembic's entry point. The URL comes from PAPYR_DATABASE_URL, never from alembic.ini."""

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

URL_VARIABLE = "PAPYR_DATABASE_URL"


def database_url() -> str:
    url = os.environ.get(URL_VARIABLE)
    if not url:
        raise SystemExit(
            f"{URL_VARIABLE} is not set. Copy .env.example to .env and fill it in, then run "
            "Alembic with `uv run --env-file .env alembic ...`."
        )
    return url


def run_migrations_offline() -> None:
    context.configure(url=database_url(), literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(database_url(), poolclass=NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
