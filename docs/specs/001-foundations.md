# 001 — Foundations (M0)

Status: approved by the owner on 2026-12-11.

Milestone: M0 in [PROJECT.MD](../../PROJECT.MD#milestones).

## Goal

Make every later milestone cheap to build and safe to change. After M0, a change can be written test-first, checked by one command locally and in CI, and run against the real services. The reviewer judges it against Papyr's own invariants, not the old project's.

M0 adds no product behaviour: no ingestion, retrieval or answering.

## Scope

1. **Repository skeleton:** a Python package at `src/papyr/`, tests at `tests/`, managed by uv with a committed `uv.lock`.
2. **Checks:** ruff (lint and format), mypy strict, gitleaks and pytest, run by `make check` and by CI on every pull request. pre-commit runs all of them except pytest before each commit.
3. **Services:** one `compose.yaml` that starts PostgreSQL with pgvector, GROBID and Langfuse, each with a health check, every port bound to `127.0.0.1` only.
4. **Database foundations:** a migration tool, a first migration that enables the `vector` extension, and a pytest fixture that gives tests a fresh, fully migrated PostgreSQL test database.
5. **Mutation testing:** `scripts/mutate.py`, run by `make mutate`, with mutants for the review gate and for the code that keeps tests away from the real library.
6. **Tests for the review gate** (`.claude/hooks/review_gate.py`), which has none today.
7. **The reviewer and the spec self-check adapted to Papyr:** the old project's checks replaced by PROJECT.MD's six invariants, plus one phrase in CLAUDE.md (see Design).
8. **`docs/developer-guide.md`:** setup, daily commands, the review-and-PR workflow, and the recipes CLAUDE.md links to, including "Change a prompt".
9. **`.gitignore` and `.env.example`.**

### Not in scope

- Any table beyond what the first migration needs. Papers, passages and the rest arrive with M2.
- The cost ledger and the LLM client (M4), the gold set and the evaluation harness (M1).
- The mechanism that fails a test when a measured prompt changes (CLAUDE.md, "Where prompts live"). It needs the evaluation folders from M1. The guide's "Change a prompt" recipe documents the procedure now and names M1 as where its test lands.
- Choosing the embedding model, the generation model or GROBID's final variant. Those are measured in M2–M4.
- Where the PDF library folder lives. M2 decides it; M0 ignores every PDF in the repository instead (AC9).

## Decisions already made

| Decision | Source |
|---|---|
| uv, ruff, mypy strict, pytest, pre-commit, GitHub Actions pinned to commit SHAs | PROJECT.MD, Stack; CLAUDE.md, Git and GitHub |
| PostgreSQL with pgvector, in Docker; tests use a real PostgreSQL test database | PROJECT.MD, Storage; CLAUDE.md, Tests |
| GROBID in Docker, started by the same compose file | PROJECT.MD, Stack |
| Langfuse, self-hosted in Docker | PROJECT.MD, Tracing |
| `make mutate` runs the mutants in `scripts/mutate.py` | CLAUDE.md, Workflow step 4 |
| The reviewer's leftover checks are adapted in M0 | PROJECT.MD, Decision log |
| Secrets come from the environment and are never committed | PROJECT.MD, Invariant 6 |
| `make` runs the tasks; the owner installed GNU Make 4.4.1 | Owner, 2026-12-10 |
| Python 3.14; M3 checks the embedding libraries support it, and drops to 3.13 if they don't | Owner, 2026-12-10 |
| Alembic with SQLAlchemy Core and psycopg 3 | Owner, 2026-12-10 |
| Langfuse gets its own PostgreSQL container, separate from Papyr's | Owner, 2026-12-10 |
| GROBID's lightweight CRF-only image in M0; the full deep-learning image is compared in M2 | Owner, 2026-12-10 |
| Docker images pinned by tag and digest | Owner, 2026-12-10 |
| gitleaks in pre-commit and CI | Owner, 2026-12-10 |
| Ruff rule sets E, W, F, I, B, UP, S, SIM, RUF and PT; line length 100 | Owner, 2026-12-10 |
| Every choice listed under "Added during implementation" before "Chosen while implementing M0" | Owner, 2026-12-11, approving this spec |
| Langfuse v4, without its optional AI gateway, in place of v3 | Owner, 2026-12-11 |

Settled while drafting: the review gate's `"onFailure": "block"` key exists. Claude Code's settings schema for hooks (as bundled with Claude Code 2.1.341) describes it: a hook that "could not start …, timed out, exited with a code other than 0 or 2, or printed JSON that is invalid" counts as exit code 2 under `block`, so the tool call is blocked. That closes one of PR #1's known limitations.

## Design

### Layout

```
pyproject.toml   uv.lock   Makefile   compose.yaml   .env.example   .gitignore
.pre-commit-config.yaml   .github/workflows/ci.yml
src/papyr/__init__.py
alembic.ini                       # no sqlalchemy.url: the URL comes from the environment
src/papyr/db/migrations/env.py    # reads PAPYR_DATABASE_URL
src/papyr/db/migrations/versions/ # first migration: CREATE EXTENSION vector
scripts/clean_test_dbs.py         # behind make clean-test-dbs
tests/conftest.py                 # the test-database fixture
tests/test_migrations.py
tests/hooks/test_review_gate.py
tests/scripts/test_mutate.py
scripts/mutate.py
docs/developer-guide.md
```

ruff and mypy cover `src`, `tests`, `scripts` and `.claude/hooks`. Claude Code runs the hook with the system `python3`, not uv's environment, so `review_gate.py` stays standard-library only. It must also run on that system Python (3.14.4 on the owner's machine today), which the guide records under Known issues, since mypy and the tests use uv's interpreter.

The owner's ruff rule set S flags pytest's `assert` (S101) and starting programs with `subprocess` (S603, S607). `pyproject.toml` ignores S101, S603 and S607 in `tests/`, and S603 and S607 in `scripts/` and `.claude/hooks/`, which run git and pytest with fixed argument lists. Every other S rule stays on everywhere, `shell=True` (S602) included. The hook's three `# noqa: S603` comments are removed, since RUF100 would flag them as unused.

### Make targets

| Target | Does |
|---|---|
| `make check` | `pre-commit run --all-files` (ruff check, ruff format check, mypy, gitleaks), then `pytest`; exits non-zero if any fails |
| `make test` | `pytest` only |
| `make mutate` | Runs every mutant; exits non-zero if any survives or is broken. Needs `make up` first |
| `make up` / `make down` | `docker compose up --wait` / `docker compose down` |
| `make clean-test-dbs` | Drops every leftover `papyr_test_*` and `papyr_guard_*` database, for example after a killed test session. It skips any database still in use, so it is safe while tests run |

pre-commit doesn't run pytest. The database tests need the services up, and docs-only commits shouldn't. `make check` and CI run the tests. The mypy hook runs in the project's locked environment (`uv run mypy`), not in an isolated pre-commit environment, so strict mode sees the project's typed dependencies.

### Services

- **PostgreSQL with pgvector**, holding the `papyr` database. Test databases are created and dropped by the fixture (below).
- **GROBID**, with a compose health check on its `/api/isalive` endpoint.
- **Langfuse v4** (without its optional AI gateway; owner, 2026-12-11): its web app and worker, plus the ClickHouse, Redis, MinIO and PostgreSQL it needs, with a compose health check on `/api/public/health`.
- Every service has a compose health check, so `docker compose up --wait` waits for each to be healthy, not only running. Compose runs no one-shot services. If implementation needs one (for example to create a bucket), it is named in "Added during implementation" and AC2 excludes only it.
- Every published port is bound to `127.0.0.1`, so nothing is reachable from the network.
- Every image is pinned as `<name>:<tag>@sha256:<digest>`, in `compose.yaml` and in CI.
- Passwords and Langfuse's keys come from a `.env` file that git ignores. `.env.example` lists every variable with a placeholder, and the guide says how to generate real values.

### Test database

A session-scoped pytest fixture opens an admin connection to the database that `PAPYR_TEST_DATABASE_URL` names. On that connection it takes the advisory lock for a new name, `papyr_test_<8 random hex characters>` (see below), creates that database, runs every migration in it, and hands tests a connection to it. At the end of the session it drops that database and releases the lock. The URL has no default in code: if it is unset, the fixture fails with a message naming `.env`.

The fixture only ever migrates and drops the database it created, whatever the URL names, so pointing the URL at `papyr` can't change or destroy the real library. Each session gets its own database, so two sessions at once (for example `make test` in two terminals) don't collide.

A session killed before its teardown (SIGKILL, or Ctrl-C twice) leaves its database behind. `make clean-test-dbs` drops those, and the guide lists this under Known issues. The script:

- considers only names matching `^papyr_(test|guard)_[0-9a-f]{8}$`, checked in Python rather than with SQL `LIKE`, where `_` is a wildcard;
- skips any database whose advisory lock it can't take with `pg_try_advisory_lock`, because its creator is still running;
- after taking a lock, checks `pg_database` again and skips the database if it has vanished in the meantime (its creator dropped it, or another clean-up run did);
- drops the rest with a plain `DROP DATABASE IF EXISTS`, never `WITH (FORCE)`, as a second safeguard: PostgreSQL refuses to drop a database that has a connection;
- prints each database it skips and still exits 0, so two overlapping runs, or a run racing a session's teardown, both succeed.

**The advisory lock.** Every test that creates a database (the fixture, the round-trip test and the guard test) takes a session-level advisory lock keyed on the database's name (`pg_advisory_lock(hashtext(name))`), on its admin connection, before `CREATE DATABASE`. It holds the lock until after `DROP DATABASE`. So a database is never without its lock while its creator lives, even when nothing is connected to it: between Alembic's commands, or while the guard's nested session hasn't connected yet. A crashed creator's connection closes, and PostgreSQL releases its lock. A hash collision between two names can only make the script skip a database, never drop one in use. That makes `make clean-test-dbs` safe while any number of test sessions run. AC3's clean-up example is the deliberate exception: its two leftovers and its sentinel are created without a lock, because they stand in for a killed session's leftovers (and M9 must be able to drop the sentinel). The lock-skip example holds its database's lock on a second connection.

The migration round-trip test (AC3) creates and drops a database of its own, also named `papyr_test_<random>`, so a failure halfway through can't break the other tests' database.

Alembic reads its URL from `PAPYR_DATABASE_URL` in `env.py` (the fixture passes its own database's URL). `alembic.ini` holds no `sqlalchemy.url`, so no credential is ever committed with the migrations.

**Where the URLs and passwords come from.** The Makefile reads `.env` (`-include .env` and `export`), so every `make` target sees `PAPYR_DATABASE_URL`, `PAPYR_TEST_DATABASE_URL` and the compose passwords. Running a tool directly takes `uv run --env-file .env`, which the guide shows. No URL or password appears in code. In CI, the workflow sets a fixed throwaway password for its PostgreSQL service container, and the two URLs built from it, as plain job environment values. That container exists only for the job and is reachable only on the runner, so the value protects nothing. AC8's passing run shows gitleaks doesn't flag it.

Because make reads `.env` as makefile syntax, while compose and uv read it as dotenv, values in `.env` are unquoted and contain no `$`: make would expand `$` and keep quotes, so the two would see different passwords. The guide generates every password with `openssl rand -hex 32`, which is also safe inside a database URL without encoding.

**Nested test sessions** (AC3's guard and "no longer exists" examples) are started as `sys.executable -m pytest <path>`, with `PAPYR_TEST_DATABASE_URL` set in the subprocess's own environment, never through `make` or `uv run`: make's `-include .env` would override the URL with the one in `.env`, and the guard example would then test nothing. The session fixture is not `autouse`; only tests that ask for it use it.

If PostgreSQL isn't reachable, the tests that need it fail with a message naming `make up`. They don't skip, because a skipped database test hides a broken migration.

### Mutation testing

`scripts/mutate.py` holds a list of mutants. Each names a file, an exact piece of text, its replacement and the tests that should catch it. The live working tree is never edited: `review_gate.py` is the hook Claude Code runs on every Bash call, and a mutant left in it would quietly weaken the gate.

For each mutant, the script:

1. copies the repository's files (tracked, plus untracked files git doesn't ignore) into a new temporary directory;
2. runs the named tests there, unmutated, as a baseline. If they don't pass, the mutant is broken;
3. checks the mutant's text occurs exactly once in the copied file. Zero or several occurrences make the mutant broken;
4. writes the mutated file in the copy and runs the named tests there;
5. counts the mutant as killed only if pytest exits 1 (tests failed), as survived if it exits 0, and as broken for any other exit code (for example 2, when the mutation breaks a test module's import so collection fails);
6. deletes the temporary directory.

Tests find the files they test relative to their own location, so they test the copy when run in it. pytest runs in the copy with the live environment's interpreter, and the pytest configuration puts `src` first on the import path (`pythonpath = ["src"]`), so `import papyr` loads the copy's mutated package, not the live one that uv's editable install points to.

Each test run, the baseline included, has a time limit: 300 seconds unless `--timeout` says otherwise. A run that hits it is stopped, with pytest's whole process group, and makes the mutant broken, for example a mutant that makes a regular expression backtrack forever. Many mutation tools count a hang as a kill instead. Papyr counts it as broken so that `make mutate` fails until a test catches the hang with a limit of its own.

The interface: `scripts/mutate.py [--repo DIR] [--mutants FILE] [--timeout SECONDS]`. By default it uses this repository and the mutant list kept in `scripts/mutate.py`, as CLAUDE.md asks. `--mutants` takes a JSON list in the same shape, and `--repo` another repository. The tests use both to run `mutate.py` on a small repository they build in a temporary directory, with mutants written for each AC6 case.

The script prints one line per mutant and exits non-zero if any mutant survived or was broken. A run killed with SIGKILL can leave its temporary copy behind in the system's temporary directory; it never touches the live tree.

M0's mutants: M1–M7 are in `review_gate.py`, and M8–M11 are in the code that keeps tests away from the real library. M8–M11 need PostgreSQL, so `make mutate` needs `make up` first.

| # | Mutation | Caught by |
|---|---|---|
| M1 | A READY verdict for any commit counts, not only HEAD's | AC4 example "READY for an older commit only" (its transcript also mentions HEAD's SHA, so the quick skip in `verdicts_for` doesn't hide the mutant) |
| M2 | A FIX FIRST verdict for HEAD is ignored | AC4 example "READY and FIX FIRST for HEAD" |
| M3 | The `OTHER_TARGET` check is removed, so `--head` is allowed | AC4 example "`--head other`" |
| M4 | `PLAIN_CREATE`'s bare words also accept `&` | AC4 example "chained" (`gh pr create --title 'x' && git push`) |
| M5 | `pushed_elsewhere` always returns False | AC4 example "remote ahead of HEAD" |
| M6 | `record` accepts any agent type, not only `code-reviewer` | AC5 example "another agent's verdict" |
| M7 | `SHELL_QUOTING` removes nothing, so quoted words hide a PR command | AC4 example "`gh pr 'create'`" |
| M8 | `tests/conftest.py`: the fixture runs migrations in the database the URL names, not the one it created | AC3 guard example (the stand-in gains an `alembic_version` table) |
| M9 | `scripts/clean_test_dbs.py`: the pattern's underscores become `.`, as `_` behaves in `LIKE` | AC3 clean-up example (the sentinel `papyrxtestx<random>` is dropped) |
| M10 | `scripts/clean_test_dbs.py`: advisory locks are ignored | AC3 lock-skip example |
| M11 | `tests/dbtools.py`: tests create their databases without the advisory lock | AC3 example "the fixture really holds the lock" |

Mutants run against the same PostgreSQL server as the real library, so M8 and M9 are chosen so they can't touch `papyr`. M9's loosened pattern still requires `test` or `guard` and 8 hex characters, so it can't match `papyr`. M8 names only the guard example, which doesn't use the session fixture, so the mutated fixture runs only in the nested session, whose URL names the stand-in.

### Review gate tests

The tests run the hook as Claude Code does: `python3 review_gate.py record` or `check`, with the event's JSON on stdin, in a temporary git repository with its own remote. Reviews are recorded only through `record` mode, from transcript files in Claude Code's JSONL format, never by writing `.git/claude-review/` directly. The tests run git and the hook with every `GIT_*` environment variable removed, so they can't touch the real repository's index even when run from inside a git hook.

### Reviewer and spec self-check

In `.claude/agents/code-reviewer.md`:

- Pass 2 item 1 becomes "Papyr's invariants" and lists PROJECT.MD's six by name: grounded citations, untrusted model output, hard spending limits, no paid API in tests, papers stay on the machine, no secrets in code, logs or traces. The `EventLog`, Tier 0 and CSP lines are removed. It keeps "no credentials in migrations".
- Pass 1 item 1 drops "timezone mistakes (UTC in the API; calendar days never converted)". In its place: "time read from the system clock instead of the injected clock" (CLAUDE.md, Tests).
- The smell section's "auth, Tier 0 handling, the hosted gateway and its client" becomes "the LLM client and its budget guard, the reply parser, citation checking, the tracing export, and migrations".
- "ruff, mypy, Prettier or ESLint" becomes "ruff or mypy", since Papyr has no JavaScript yet.

In `.claude/skills/spec-self-check/SKILL.md`, the examples "a fixed number of days in place of calendar months" and "privacy tiers" become Papyr ones: "a citation that names the right paper but the wrong page" and "spending limits".

In `CLAUDE.md`, "Prompts" step 1, "the data's tier" becomes "what data leaves the machine". CLAUDE.md is the owner's file; the owner approved this one change with this spec on 2026-12-11.

### CI

One GitHub Actions workflow on every pull request and push to `main`. It runs `uv sync --locked` and `make check`, with a PostgreSQL-with-pgvector service container for the database tests. pre-commit's gitleaks hook scans only staged changes, so in CI, where nothing is staged, it finds nothing. CI therefore runs gitleaks itself over every commit in the pull request, so a secret committed with `git commit --no-verify` still fails CI. Every action is pinned to a commit SHA, with the version in a comment. The owner then makes its job a required check on `main`.

## Acceptance criteria

**AC1 — One command checks everything.** On a fresh clone with services up:
- `make check` exits 0.
- Adding this correctly formatted function to `src/papyr/__init__.py` makes `make check` exit non-zero, and its output contains mypy's `[no-untyped-def]`:
  ```python
  def f(x):
      return x
  ```
- Adding an unused `import os` makes it exit non-zero, and its output contains ruff's `F401`.
- Adding `import subprocess` and `subprocess.run("true", shell=True)` to a file in `tests/` makes it exit non-zero, and its output contains ruff's `S602`, so the S rules aren't switched off wholesale for tests.

**AC2 — Services start healthy, on localhost only.**
- `make up` exits 0. Straight after it, the services listed by `docker compose ps -a --format json` are exactly those named by `docker compose config --services`, and each shows `"Health": "healthy"`. A service that isn't running, or has no health check, fails this example.
- Straight after `make up`, GROBID's `/api/isalive` and Langfuse's `/api/public/health` answer with HTTP 200 on `127.0.0.1`.
- `docker compose ps --format json` shows every published port on `127.0.0.1`, none on `0.0.0.0`.
- Every `image:` in `compose.yaml` and in the CI workflow matches `<name>:<tag>@sha256:<64 hex characters>`.

**AC3 — Migrations run on a real database, and tests never touch the real one.**
- In the fixture's database, `SELECT extname FROM pg_extension WHERE extname = 'vector'` returns one row.
- In a database of its own, downgrading to the base revision removes the extension, so the query returns no rows. Upgrading again restores it.
- The guard is tested without ever pointing at `papyr`: the test creates a stand-in database `papyr_guard_<random>` holding a sentinel table, runs a test session with `PAPYR_TEST_DATABASE_URL` naming it, and checks that the session exits 0, that it printed the stand-in's name as the database its fixture's admin connection used, that the stand-in and its sentinel table are still there, and that the stand-in holds no `alembic_version` table. It then drops the stand-in.
- After a test session ends, the database it created no longer exists. The outer test runs the session as a subprocess whose test prints the result of `SELECT current_database()`. The outer test checks that the printed name matches `^papyr_test_[0-9a-f]{8}$` and that `pg_database` has no row with that name, so the example can't pass on an empty or wrong name, and a concurrent session's database doesn't affect it.
- With one leftover `papyr_test_<random>` database, one leftover `papyr_guard_<random>` database, and a sentinel database `papyrxtestx<8 random hex characters>` present, `make clean-test-dbs`, run from inside a test session, exits 0. It drops the two leftovers and leaves the sentinel and the running session's own database in place. The sentinel's name is outside the pattern but matches an unescaped `LIKE 'papyr_test_%'` and M9's loosened pattern, so the example doesn't depend on a `papyr` database existing. The test then drops the sentinel.
- A `papyr_test_<random>` database with no connection, whose advisory lock another connection holds, is left in place by `make clean-test-dbs`, and the script's output names it as skipped.
- During a test session, `pg_try_advisory_lock(hashtext(<the session's database name>))` on another connection returns false, so the fixture really holds the lock.
- With PostgreSQL stopped, `make test` fails, and its output names `make up`. It doesn't pass by skipping.
- With `PAPYR_TEST_DATABASE_URL` unset, `uv run pytest` fails, and its output names `.env`.

**AC4 — The review gate decides correctly.** Each example runs the hook's `check` mode as described in "Review gate tests", and asserts the whole result: allowed (exit 0, no output) or denied (exit 0, a `deny` decision whose reason contains the quoted words).

| Command | Reviews recorded | Expected |
|---|---|---|
| `git status` | none | Allowed |
| `gh pr create --title 'x' --body-file b.md` | READY for HEAD | Allowed |
| same | none | Denied: "hasn't passed" |
| same | READY for an older commit only, in a transcript that also mentions HEAD's SHA elsewhere | Denied: "hasn't passed" |
| same | READY and FIX FIRST for HEAD, as two runs of one resumed transcript | Denied: "FIX FIRST" |
| `gh pr new --title 'x'` | none | Denied: "hasn't passed" |
| `gh pr 'create' --title 'x'` | none | Denied: "on its own" |
| `gh -R o/r pr create --title 'x'` | READY for HEAD | Denied: "on its own" |
| `gh api graphql -f query=x` | READY for HEAD | Denied: "on its own" |
| `gh api repos/o/r/pulls -f title=x` | READY for HEAD | Denied: "on its own" |
| `gh pr create --title 'x' && git push` (chained) | READY for HEAD | Denied: "on its own" |
| `cd sub && gh pr create --title 'x'` | READY for HEAD | Denied: "on its own" |
| `gh pr create --head other --title 'x'` | READY for HEAD | Denied: "on its own" |
| `git commit -m "then gh pr create"` | READY for HEAD | Denied: "only mentions opening a PR" |
| `gh pr create --title 'x'`, with the remote branch ahead of HEAD (remote ahead of HEAD) | READY for HEAD | Denied: "remote has commits" |
| `gh pr create --title 'x'`, run outside a git repository | none | Denied: "failed while checking" |

**AC5 — The gate records only the reviewer.**
- After `record` runs for a `code-reviewer` transcript ending `VERDICT: READY <HEAD>`, `check` allows `gh pr create --title 'x'`.
- After `record` runs for another agent's transcript with the same verdict (another agent's verdict), `check` denies it with "hasn't passed".

**AC6 — Mutation testing catches what it should, and never touches the live tree.**
- With services up, `make mutate` reports M1–M11 as killed and exits 0.
- A mutant whose tests can't catch it (a mutation in a comment) is reported as survived, and the script exits non-zero.
- A mutant whose text occurs twice, or not at all, is reported as broken, and the script exits non-zero.
- A mutant naming a test path that doesn't exist is reported as broken, not killed.
- A mutant whose named tests already fail unmutated is reported as broken, not killed.
- A mutant whose baseline passes, but which makes the test module fail to import (pytest exits 2), is reported as broken, not killed.
- A mutant in the test repository's `src/papyr` package, caught by a test that imports `papyr`, is reported as killed. The test repository's pytest configuration is copied from this repository's `pyproject.toml`, so the example fails if that file lacks `pythonpath = ["src"]`: the live `papyr` would be imported instead, and the mutant wouldn't be reported killed.
- With `--timeout 5`, a mutant that makes its test start a child process that writes its PID to a file and sleeps for 60 seconds, then wait for it, is reported as broken. The baseline passes quickly, so only the mutated run hits the limit. The whole `mutate.py` run finishes in under 15 seconds, and afterwards no process with the recorded PID is alive, so killing only pytest and not its process group fails the example.
- During a run, and after a run that `mutate.py` is stopped in with SIGINT or SIGKILL, every file in the live working tree is byte-for-byte what it was before, and `git status --porcelain` is unchanged.

**AC7 — The reviewer checks Papyr's invariants.**
- `git grep -n -i -e 'EventLog' -e 'Tier 0' -e 'CSP' -e 'gateway' -e 'calendar' -e 'privacy tier' -e 'Prettier' -e "data's tier" -- .claude CLAUDE.md` prints nothing.
- The reviewer's Pass 2 item 1 names all six PROJECT.MD invariants.

**AC8 — CI runs the same checks.** A pull request runs the workflow, and it passes. Every `uses:` line ends in a 40-character commit SHA. Pushing the unannotated function from AC1 to a pull request's branch makes the workflow fail. A commit holding the fake token from AC9, made with `git commit --no-verify` and pushed to a pull request's branch, makes the workflow fail with gitleaks in its log.

**AC9 — No secrets or local files get committed.**
- `.gitignore` covers `.env`, `__pycache__/`, `.venv/`, `.mypy_cache/`, `.ruff_cache/`, `.pytest_cache/` and `*.pdf` anywhere: `git check-ignore -q some/folder/paper.pdf` exits 0.
- `.env.example` holds placeholders only, unquoted and without `$`.
- Staging a file that holds a fake GitHub token (`ghp_` followed by 36 random-looking letters and digits, so an entropy threshold doesn't skip it) makes the commit fail in pre-commit, and makes `make check` exit non-zero with gitleaks in the output.
- `alembic.ini` has no `sqlalchemy.url` value, and `env.py` reads `PAPYR_DATABASE_URL`. `.env.example` lists it and `PAPYR_TEST_DATABASE_URL` with placeholder passwords.
- After `make up` and `make check`, `git status --porcelain` is empty.

**AC10 — The developer guide gets someone from clone to green.** Following `docs/developer-guide.md` on a fresh clone (install the prerequisites, create `.env`, `make up`, `make check`) ends with `make check` exiting 0. The guide has the recipes "Add a migration", "Add a mutant" and "Change a prompt", plus a "Known issues" section.

### What isn't tested, and why

- `compose.yaml`, the Makefile and the CI workflow: AC2 and AC8 check them by running them, and a unit test would only repeat their text.
- The developer guide: AC10 is checked by following it once on a fresh clone.
- Checked once by hand, not by pytest, because they run the whole toolchain or the whole suite: AC1's examples, AC2, AC7, AC9's pre-commit, gitleaks and `git status` examples, `make mutate` (AC6's first example), and stopping the real PostgreSQL service (AC3; the test uses an unreachable server instead). AC8 is checked by the M0 pull request's own CI runs. The fake token for AC9 is generated at run time and never written to a tracked file.

## Open questions

None. All eight questions of the first draft were answered by the owner on 2026-12-10 and moved to the decisions table.

## Added during implementation

Proposed by Claude while closing review findings, and confirmed by the owner on 2026-12-11 when approving this spec (see the decisions table). Choices made while implementing M0 go in a new list below, for the owner's review in the M0 pull request.

### Test database

1. **Each test session gets its own database,** `papyr_test_<8 random hex characters>`, and the fixture drops only the database it created, whatever the URL names.
2. **The fixture's guard is tested against a stand-in database** (`papyr_guard_<random>`), never against `papyr`, so a fixture bug can't drop the real library during the test that checks it.
3. **AC3's nested test session prints `SELECT current_database()`,** and the outer test checks the name's pattern before checking the database is gone, so the example can't pass on an empty or wrong name.
4. **The migration round-trip test uses a database of its own,** also named `papyr_test_*`.
5. **`make clean-test-dbs` drops leftover `papyr_test_*` and `papyr_guard_*` databases, and is safe while tests run.** It matches names exactly, with a regular expression in Python, not SQL `LIKE`. It skips any database whose advisory lock is held, re-checks that a locked database still exists, and drops the rest with a plain `DROP DATABASE IF EXISTS`, never `WITH (FORCE)`. It reports skipped databases and exits 0, even when racing a teardown or another clean-up. The guide lists killed sessions under Known issues.
6. **Every test that creates a database holds an advisory lock keyed on its name, from before `CREATE DATABASE` until after `DROP DATABASE`,** so a concurrent `make clean-test-dbs` can't drop it even when nothing is connected to it. The exception is AC3's clean-up example, whose leftovers and sentinel are deliberately unlocked.
7. **`PAPYR_TEST_DATABASE_URL` has no default in code;** the fixture fails with a message naming `.env` if it's unset.
8. **The Makefile reads `.env` and exports it;** tools run directly use `uv run --env-file .env`. Values in `.env` are unquoted and contain no `$`, and the guide generates passwords with `openssl rand -hex 32`. CI uses a fixed throwaway password for its service container, as a plain job environment value.
9. **Nested test sessions run as `sys.executable -m pytest`,** with the URL in the subprocess's environment, never through `make`. The session fixture is not `autouse`. The guard example also checks that the nested session's admin connection used the stand-in.
10. **Alembic reads `PAPYR_DATABASE_URL`;** `alembic.ini` holds no URL.

### Mutation testing

1. **Mutants run in a temporary copy of the working tree,** tracked files plus untracked files git doesn't ignore, not of HEAD, and never in the live tree, because the live `review_gate.py` guards every Bash call.
2. **A mutant counts as killed only if pytest exits 1 after a passing baseline,** as survived if it exits 0, and as broken otherwise. That includes exit 2, when the mutation breaks a test module's import: such a mutant fails `make mutate` until it is rewritten.
3. **pytest in a mutant's copy imports the copy's `src`** (`pythonpath = ["src"]`), so mutants in `src/papyr` (such as milestone M4's budget guard) really run. The `src` example in AC6 uses a package named `papyr` and this repository's pytest configuration, so it fails if `pyproject.toml` lacks that setting.
4. **`mutate.py` takes `--repo` and `--mutants`** (a JSON list in the same shape as the built-in list), so its tests run it on a small repository they build.
5. **`mutate.py` takes `--timeout SECONDS` (default 300),** which covers the baseline run too and stops pytest's whole process group. A run that times out makes the mutant broken, not killed, unlike many mutation tools, so a hang fails `make mutate` until a test catches it. AC6's timeout example uses a sleeping child process, so it also checks that the whole process group is stopped.
6. **A `mutate.py` run killed with SIGKILL may leave its temporary copy behind** in the system's temporary directory. It never touches the live tree.
7. **A seventh mutant (M7)** for the quote-stripping that stops a quoted subcommand hiding a PR command.
8. **Mutants M8 and M9 for the code that keeps tests away from the real library:** the fixture migrating the URL's database, and `clean_test_dbs`'s pattern behaving like `LIKE`. Both are chosen so they can't touch `papyr`, and `make mutate` needs `make up` first.

### Checks and CI

1. **pre-commit runs ruff, mypy and gitleaks, but not pytest; `make check` runs pre-commit, then pytest.** Commits don't depend on the services being up.
2. **The mypy hook runs in the project's locked environment** (`uv run mypy`).
3. **ruff and mypy also cover `scripts` and `.claude/hooks`,** and `review_gate.py` stays standard-library only, because Claude Code runs it with the system `python3`.
4. **Ruff's S rules are relaxed only where the code needs it:** S101, S603 and S607 in `tests/`, and S603 and S607 in `scripts/` and `.claude/hooks/`. The hook's `# noqa: S603` comments are removed.
5. **CI runs gitleaks over every commit in the pull request,** because pre-commit's hook sees only staged changes and finds nothing in CI.
6. **Every `*.pdf` in the repository is ignored,** until M2 decides where the library lives.

### Services

1. **Every compose service has a health check,** with no one-shot services unless one is named here.
2. **AC2 compares `docker compose ps -a` with `docker compose config --services`,** so a service that isn't running can't pass by not being listed.

### Review gate and reviewer

1. **The review gate tests strip `GIT_*` environment variables,** and record reviews only through the hook's `record` mode.
2. **The guide records that the hook runs on the system Python.**
3. **The reviewer's list of risky areas also names the reply parser and the tracing export,** besides the LLM client and its budget guard, citation checking, and migrations.

### Chosen while implementing M0 (for the owner's review in the M0 pull request)

1. **Langfuse v4 without its AI gateway**, decided by the owner on 2026-12-11 (the spec said v3; v4 is the current release). Its containers get `HOSTNAME=0.0.0.0` so they listen inside the container on every interface and health checks can use `127.0.0.1`; host ports stay on `127.0.0.1`. The worker's health check uses `node`, since its image has no `wget` or `curl`. Langfuse's telemetry is turned off.
2. **Images:** `pgvector/pgvector:1.0.0-pg18` (PostgreSQL 18, volume at `/var/lib/postgresql`), `lfoppiano/grobid:0.9.1-crf`, ClickHouse 26.3.62.3, Redis 7.4.12, PostgreSQL 17.12 for Langfuse, and Chainguard's MinIO, whose only free tag is `latest` (pinned by digest like the rest). Only Papyr's PostgreSQL, GROBID, Langfuse's web UI and MinIO's API (for the SDK's media uploads) publish ports.
3. **pytest's import path is `["src", "tests"]`.** Test helpers live in `tests/dbtools.py`; the nested session's probe is `tests/probes/probe_session.py`, which pytest never collects on its own.
4. **Two AC3 examples run in an equivalent form:** "PostgreSQL stopped" uses an unreachable server (port 1) rather than stopping the shared service mid-suite, and "URL unset" runs the nested session with `python -m pytest` rather than `uv run pytest`.
5. **`mutate.py` runs pytest with `PYTHONDONTWRITEBYTECODE=1`.** Fault injection found that otherwise a same-length mutation written within a second of the baseline runs the baseline's stale bytecode and survives. The killed-mutant example asserts the setting; this fault can't be a kept mutant, because `mutate.py` would have to mutation-test itself under the setting it removes.
6. **Mutants M10 and M11** for the advisory lock, from fault injection: the clean-up ignoring locks, and tests creating databases without one. Both can only reach `papyr_test_*` databases.
7. **The Makefile's `PYTHON` variable** (default `uv run python`) runs the scripts; tests pass `PYTHON=<sys.executable>` so a mutant's copy doesn't build a fresh environment.
8. **`make clean-test-dbs` connects through `PAPYR_TEST_DATABASE_URL`,** and reports a database PostgreSQL refuses to drop because it has a connection as skipped, then continues and exits 0.
9. **CI's gitleaks range:** a pull request's base to head; a push to `main`, `before..after`; a new branch, everything reachable from it. gitleaks runs from its Docker image, pinned by digest.
10. **pre-commit's gitleaks hook is pinned to a commit** (v8.30.0); ruff and mypy run as local hooks through `uv run`.
11. **The hook stays valid on Python 3.12:** ruff targets 3.12 for `.claude/hooks/`, because Claude Code runs the hook with the system `python3`, which may be older than the project's 3.14. The gate tests run the hook with the first `python3` on `PATH` outside the project's environment, so CI (whose system Python is 3.12) catches syntax newer than that.
12. **`mutate.py` reports a mutant whose file lies outside the repository as broken,** so a mistaken absolute or `..` path can't edit the live tree; and it kills pytest's process group after every run, not only on timeout, so children a finished run left behind stop too.
13. **`.python-version` pins Python 3.14.** `requires-python = ">=3.14"` alone let uv pick 3.15 on CI's first run. CI also prints the system `python3` the gate tests run the hook with.
