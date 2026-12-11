# Papyr's tasks. Every target sees the variables in .env (see .env.example); values there are
# unquoted and contain no `$`, since make reads the file as makefile syntax.
-include .env
export

# The interpreter for scripts. Tests that run a target from inside a mutant's copy pass their own
# (PYTHON=<sys.executable>), so uv doesn't build a fresh environment in each copy.
PYTHON ?= uv run python

.PHONY: check test mutate up down clean-test-dbs

check:
	uv run pre-commit run --all-files
	uv run pytest

test:
	uv run pytest

mutate:
	$(PYTHON) scripts/mutate.py

up:
	docker compose up --wait

down:
	docker compose down

clean-test-dbs:
	$(PYTHON) scripts/clean_test_dbs.py
