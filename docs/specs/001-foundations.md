# 001 — Foundations (M0)

Status: draft, awaiting the owner's approval. No code is written until it's approved.

Milestone: M0 in [PROJECT.MD](../../PROJECT.MD#milestones).

## Goal

Make every later milestone cheap to build and safe to change. After M0, a change can be written test-first, checked by one command locally and in CI, and run against the real services. The reviewer judges it against Papyr's own invariants, not the old project's.

M0 adds no product behaviour: no ingestion, retrieval or answering.

## Scope

1. **Repository skeleton:** a Python package at `src/papyr/`, tests at `tests/`, managed by uv with a committed `uv.lock`.
2. **Checks:** ruff (lint and format), mypy strict, gitleaks and pytest, run by `make check` and by CI on every pull request. pre-commit runs all of them except pytest before each commit.
3. **Services:** one `compose.yaml` that starts PostgreSQL with pgvector, GROBID and Langfuse, each with a health check, every port bound to `127.0.0.1` only.
4. **Database foundations:** a migration tool, a first migration that enables the `vector` extension, and a pytest fixture that gives tests a fresh, fully migrated PostgreSQL test database.
5. **Mutation testing:** `scripts/mutate.py`, run by `make mutate`, with mutants for the review gate.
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

### Make targets

| Target | Does |
|---|---|
| `make check` | `pre-commit run --all-files` (ruff check, ruff format check, mypy, gitleaks), then `pytest`; exits non-zero if any fails |
| `make test` | `pytest` only |
| `make mutate` | Runs every mutant; exits non-zero if any survives or is broken |
| `make up` / `make down` | `docker compose up --wait` / `docker compose down` |
| `make clean-test-dbs` | Drops every leftover `papyr_test_*` and `papyr_guard_*` database, for example after a killed test session. It skips any database still in use, so it is safe while tests run |

pre-commit doesn't run pytest. The database tests need the services up, and docs-only commits shouldn't. `make check` and CI run the tests. The mypy hook runs in the project's locked environment (`uv run mypy`), not in an isolated pre-commit environment, so strict mode sees the project's typed dependencies.

### Services

- **PostgreSQL with pgvector**, holding the `papyr` database. Test databases are created and dropped by the fixture (below).
- **GROBID**, with a compose health check on its `/api/isalive` endpoint.
- **Langfuse v3**: its web app and worker, plus the ClickHouse, Redis, MinIO and PostgreSQL it needs, with a compose health check on `/api/public/health`.
- Every service has a compose health check, so `docker compose up --wait` waits for each to be healthy, not only running. Compose runs no one-shot services. If implementation needs one (for example to create a bucket), it is named in "Added during implementation" and AC2 excludes only it.
- Every published port is bound to `127.0.0.1`, so nothing is reachable from the network.
- Every image is pinned as `<name>:<tag>@sha256:<digest>`, in `compose.yaml` and in CI.
- Passwords and Langfuse's keys come from a `.env` file that git ignores. `.env.example` lists every variable with a placeholder, and the guide says how to generate real values.

### Test database

A session-scoped pytest fixture connects to the server named by `PAPYR_TEST_DATABASE_URL` (defaulting to the compose service's maintenance database). It creates a new database named `papyr_test_<8 random hex characters>`, runs every migration, hands tests a connection, and drops that database at the end of the session.

The fixture only ever drops the database it created, whatever the URL names, so pointing the URL at `papyr` can't destroy the real library. Each session gets its own database, so two sessions at once (for example `make test` in two terminals) don't collide.

A session killed before its teardown (SIGKILL, or Ctrl-C twice) leaves its database behind. `make clean-test-dbs` drops those, and the guide lists this under Known issues. It issues a plain `DROP DATABASE` for each, never `WITH (FORCE)`: PostgreSQL refuses to drop a database that has a connection, so a running session's database survives. The script prints each database it skips this way and still exits 0. A session caught in the moment between creating its database and connecting to it can still lose it; that session then fails with PostgreSQL's "does not exist" error, and the guide lists this too.

The migration round-trip test (AC3) creates and drops a database of its own, also named `papyr_test_<random>`, so a failure halfway through can't break the other tests' database.

Alembic reads its URL from `PAPYR_DATABASE_URL` in `env.py` (the fixture passes its own database's URL). `alembic.ini` holds no `sqlalchemy.url`, so no credential is ever committed with the migrations.

If PostgreSQL isn't reachable, the tests that need it fail with a message naming `make up`. They don't skip, because a skipped database test hides a broken migration.

### Mutation testing

`scripts/mutate.py` holds a list of mutants. Each names a file, an exact piece of text, its replacement and the tests that should catch it. The live working tree is never edited: `review_gate.py` is the hook Claude Code runs on every Bash call, and a mutant left in it would quietly weaken the gate.

For each mutant, the script:

1. copies the repository's files (tracked, plus untracked files git doesn't ignore) into a new temporary directory;
2. runs the named tests there, unmutated, as a baseline. If they don't pass, the mutant is broken;
3. checks the mutant's text occurs exactly once in the copied file. Zero or several occurrences make the mutant broken;
4. writes the mutated file in the copy and runs the named tests there;
5. counts the mutant as killed only if pytest exits 1 (tests failed), as survived if it exits 0, and as broken for any other exit code (for example 4 or 5: a wrong test path or no tests collected);
6. deletes the temporary directory.

Tests find the files they test relative to their own location, so they test the copy when run in it. pytest runs in the copy with the live environment's interpreter, and the pytest configuration puts `src` first on the import path (`pythonpath = ["src"]`), so `import papyr` loads the copy's mutated package, not the live one that uv's editable install points to.

Each test run, the baseline included, has a time limit: 300 seconds unless `--timeout` says otherwise. A run that hits it is stopped, with pytest's whole process group, and makes the mutant broken, for example a mutant that makes a regular expression backtrack forever. Many mutation tools count a hang as a kill instead. Papyr counts it as broken so that `make mutate` fails until a test catches the hang with a limit of its own.

The interface: `scripts/mutate.py [--repo DIR] [--mutants FILE] [--timeout SECONDS]`. By default it uses this repository and the mutant list kept in `scripts/mutate.py`, as CLAUDE.md asks. `--mutants` takes a JSON list in the same shape, and `--repo` another repository. The tests use both to run `mutate.py` on a small repository they build in a temporary directory, with mutants written for each AC6 case.

The script prints one line per mutant and exits non-zero if any mutant survived or was broken. A run killed with SIGKILL can leave its temporary copy behind in the system's temporary directory; it never touches the live tree.

M0's mutants, all in `review_gate.py`:

| # | Mutation | Caught by |
|---|---|---|
| M1 | A READY verdict for any commit counts, not only HEAD's | AC4 example "READY for an older commit only" (its transcript also mentions HEAD's SHA, so the quick skip in `verdicts_for` doesn't hide the mutant) |
| M2 | A FIX FIRST verdict for HEAD is ignored | AC4 example "READY and FIX FIRST for HEAD" |
| M3 | The `OTHER_TARGET` check is removed, so `--head` is allowed | AC4 example "`--head other`" |
| M4 | `PLAIN_CREATE`'s bare words also accept `&` | AC4 example "chained" (`gh pr create --title 'x' && git push`) |
| M5 | `pushed_elsewhere` always returns False | AC4 example "remote ahead of HEAD" |
| M6 | `record` accepts any agent type, not only `code-reviewer` | AC5 example "another agent's verdict" |
| M7 | `SHELL_QUOTING` removes nothing, so quoted words hide a PR command | AC4 example "`gh pr 'create'`" |

### Review gate tests

The tests run the hook as Claude Code does: `python3 review_gate.py record` or `check`, with the event's JSON on stdin, in a temporary git repository with its own remote. Reviews are recorded only through `record` mode, from transcript files in Claude Code's JSONL format, never by writing `.git/claude-review/` directly. The tests run git and the hook with every `GIT_*` environment variable removed, so they can't touch the real repository's index even when run from inside a git hook.

### Reviewer and spec self-check

In `.claude/agents/code-reviewer.md`:

- Pass 2 item 1 becomes "Papyr's invariants" and lists PROJECT.MD's six by name: grounded citations, untrusted model output, hard spending limits, no paid API in tests, papers stay on the machine, no secrets in code, logs or traces. The `EventLog`, Tier 0 and CSP lines are removed. It keeps "no credentials in migrations".
- Pass 1 item 1 drops "timezone mistakes (UTC in the API; calendar days never converted)". In its place: "time read from the system clock instead of the injected clock" (CLAUDE.md, Tests).
- The smell section's "auth, Tier 0 handling, the hosted gateway and its client" becomes "the LLM client and its budget guard, the reply parser, citation checking, the tracing export, and migrations".
- "ruff, mypy, Prettier or ESLint" becomes "ruff or mypy", since Papyr has no JavaScript yet.

In `.claude/skills/spec-self-check/SKILL.md`, the examples "a fixed number of days in place of calendar months" and "privacy tiers" become Papyr ones: "a citation that names the right paper but the wrong page" and "spending limits".

In `CLAUDE.md`, "Prompts" step 1, "the data's tier" becomes "what data leaves the machine". CLAUDE.md is the owner's file, so this one change is listed for the owner to approve here.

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

**AC2 — Services start healthy, on localhost only.**
- `make up` exits 0. Straight after it, the services listed by `docker compose ps -a --format json` are exactly those named by `docker compose config --services`, and each shows `"Health": "healthy"`. A service that isn't running, or has no health check, fails this example.
- Straight after `make up`, GROBID's `/api/isalive` and Langfuse's `/api/public/health` answer with HTTP 200 on `127.0.0.1`.
- `docker compose ps --format json` shows every published port on `127.0.0.1`, none on `0.0.0.0`.
- Every `image:` in `compose.yaml` and in the CI workflow matches `<name>:<tag>@sha256:<64 hex characters>`.

**AC3 — Migrations run on a real database, and tests never touch the real one.**
- In the fixture's database, `SELECT extname FROM pg_extension WHERE extname = 'vector'` returns one row.
- In a database of its own, downgrading to the base revision removes the extension, so the query returns no rows. Upgrading again restores it.
- The guard is tested without ever pointing at `papyr`: the test creates a stand-in database `papyr_guard_<random>` holding a sentinel table, runs a test session with `PAPYR_TEST_DATABASE_URL` naming it, and checks the stand-in and its table are still there. It then drops the stand-in.
- After a test session ends, the database it created no longer exists. The outer test runs the session as a subprocess whose test prints the result of `SELECT current_database()`. The outer test checks that the printed name matches `^papyr_test_[0-9a-f]{8}$` and that `pg_database` has no row with that name, so the example can't pass on an empty or wrong name, and a concurrent session's database doesn't affect it.
- With one leftover `papyr_test_<random>` and one leftover `papyr_guard_<random>` database present, `make clean-test-dbs`, run from inside a test session, exits 0, drops both, and leaves `papyr` and the running session's own database in place.
- With PostgreSQL stopped, `make test` fails, and its output names `make up`. It doesn't pass by skipping.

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
- `make mutate` reports M1–M7 as killed and exits 0.
- A mutant whose tests can't catch it (a mutation in a comment) is reported as survived, and the script exits non-zero.
- A mutant whose text occurs twice, or not at all, is reported as broken, and the script exits non-zero.
- A mutant naming a test path that doesn't exist is reported as broken, not killed.
- A mutant whose named tests already fail unmutated is reported as broken, not killed.
- A mutant in the test repository's `src/papyr` package, caught by a test that imports `papyr`, is reported as killed. The test repository's pytest configuration is copied from this repository's `pyproject.toml`, so the example fails if that file lacks `pythonpath = ["src"]`: the live `papyr` would be imported instead, and the mutant wouldn't be reported killed.
- With `--timeout 5`, a mutant that makes its test start a child process that writes its PID to a file and sleeps for 60 seconds, then wait for it, is reported as broken. The baseline passes quickly, so only the mutated run hits the limit. The whole `mutate.py` run finishes in under 15 seconds, and afterwards no process with the recorded PID is alive, so killing only pytest and not its process group fails the example.
- During a run, and after a run that `mutate.py` is stopped in with SIGINT or SIGKILL, every file in the live working tree is byte-for-byte what it was before, and `git status --porcelain` is unchanged.

**AC7 — The reviewer checks Papyr's invariants.**
- `git grep -n -i -e 'EventLog' -e 'Tier 0' -e 'CSP' -e 'gateway' -e 'calendar' -e 'privacy tier' -e 'Prettier' -e "data's tier" -- .claude CLAUDE.md` prints nothing.
- The reviewer's Pass 2 item 1 names all six PROJECT.MD invariants.

**AC8 — CI runs the same checks.** A pull request runs the workflow, and it passes. Every `uses:` line ends in a 40-character commit SHA. Pushing the unannotated function from AC1 to a pull request's branch makes the workflow fail. A commit holding the fake token from AC9, made with `git commit --no-verify` and pushed to a pull request's branch, makes the workflow fail with gitleaks in its log.

**AC9 — No secrets or local files get committed.**
- `.gitignore` covers `.env`, `__pycache__/`, `.venv/`, `.mypy_cache/`, `.ruff_cache/`, `.pytest_cache/` and `*.pdf` anywhere: `git check-ignore -q some/folder/paper.pdf` exits 0.
- `.env.example` holds placeholders only.
- Staging a file that holds a fake GitHub token (`ghp_` followed by 36 random-looking letters and digits, so an entropy threshold doesn't skip it) makes the commit fail in pre-commit, and makes `make check` exit non-zero with gitleaks in the output.
- `alembic.ini` has no `sqlalchemy.url` value, and `env.py` reads `PAPYR_DATABASE_URL`, which `.env.example` lists with a placeholder.
- After `make up` and `make check`, `git status --porcelain` is empty.

**AC10 — The developer guide gets someone from clone to green.** Following `docs/developer-guide.md` on a fresh clone (install the prerequisites, create `.env`, `make up`, `make check`) ends with `make check` exiting 0. The guide has the recipes "Add a migration", "Add a mutant" and "Change a prompt", plus a "Known issues" section.

### What isn't tested, and why

- `compose.yaml`, the Makefile and the CI workflow: AC2 and AC8 check them by running them, and a unit test would only repeat their text.
- The developer guide: AC10 is checked by following it once on a fresh clone.

## Open questions

None. All eight questions of the first draft were answered by the owner on 2026-12-10 and moved to the decisions table.

## Added during implementation

### Added after the first spec review (for the owner to confirm)

The code-reviewer agent's review of commit 979260e found gaps. I closed them with these choices, which the owner hasn't made yet:

1. **Each test session gets its own database** (`papyr_test_<random>`), and the fixture drops only what it created. This replaces "drop and recreate `papyr_test`", which could have dropped whatever database the URL named.
2. **Mutants run in a temporary copy of the repository,** never in the live tree, because the live `review_gate.py` guards every Bash call.
3. **A mutant counts as killed only if pytest exits 1 after a passing baseline.** Any other result makes it broken.
4. **pre-commit runs ruff, mypy and gitleaks but not pytest; `make check` runs pre-commit, then pytest.** That keeps commits independent of the services. gitleaks reaches CI through the commit scan in item 6 of the second list, not through pre-commit.
5. **Every `*.pdf` in the repository is ignored,** until M2 decides where the library lives.
6. **The review gate tests strip `GIT_*` environment variables,** and record reviews only through the hook's `record` mode.
7. **A seventh mutant (M7)** for the quote-stripping that stops `gh pr 'create'` hiding a PR command.

### Added after the second spec review (for the owner to confirm)

The review of commit 2cfcd48 found more gaps. I closed them with these choices:

1. **The fixture's guard is tested against a stand-in database,** never against `papyr`, so a fixture bug can't drop the real library during the test that checks it.
2. **`make clean-test-dbs`** drops databases left by killed test sessions, and the guide lists the case under Known issues.
3. **Every compose service has a health check,** and AC2 checks all of them, with no one-shot services unless one is named here.
4. **pytest in a mutant's copy imports the copy's `src`** (`pythonpath = ["src"]`), so future mutants in `src/papyr` (such as M4's budget guard) really run.
5. **`mutate.py` takes `--repo` and `--mutants`,** so its tests run it on a small repository they build, and each mutant's test run is limited to 5 minutes (see the third list for `--timeout`).
6. **CI also runs gitleaks over every commit in the pull request,** because the pre-commit hook only sees staged changes.
7. **Alembic reads `PAPYR_DATABASE_URL`;** `alembic.ini` holds no URL.
8. **The migration round-trip test uses a database of its own,** and **the mypy hook runs in the project's locked environment.**

### Added after the third spec review (for the owner to confirm)

The review of commit 499869e found four gaps in the text added after the second review. I closed them with these choices:

1. **gitleaks runs in CI only through its own scan of the pull request's commits.** pre-commit's staged-only hook finds nothing in CI, and the spec no longer claims otherwise.
2. **The `src` example uses a package named `papyr` and this repository's pytest configuration,** so it fails if `pyproject.toml` lacks `pythonpath = ["src"]`.
3. **`mutate.py` takes `--timeout SECONDS` (default 300),** which also covers the baseline run and stops pytest's whole process group. A run that times out makes the mutant broken, not killed, unlike many mutation tools, so a hang fails `make mutate` until a test catches it.
4. **AC2 compares `docker compose ps -a` with `docker compose config --services`,** so a service that isn't running can't pass by not being listed.
5. **Smaller choices:** `make clean-test-dbs` also drops `papyr_guard_*` databases (the fourth list makes it safe while tests run); the round-trip database is named `papyr_test_*`; a nested test session prints its database's name for AC3; the guide records that the hook runs on the system Python.

### Added after the fourth spec review (for the owner to confirm)

The review of commit 916c69e found three gaps. I closed them with these choices:

1. **`make clean-test-dbs` is safe while tests run.** It never uses `DROP DATABASE ... WITH (FORCE)`, so PostgreSQL refuses to drop a database that has a connection. The script skips those databases, says so, and exits 0. AC3 runs it from inside a test session and checks that the session's own database survives. This replaces the third review's "isn't run while tests run".
2. **The timeout example tests the process-group kill.** The mutation starts a sleeping child process, the limit is 5 seconds, the run must finish in under 15, and the child must be dead afterwards.
3. **The "database no longer exists" example can't pass with an empty or wrong name.** The nested session prints `SELECT current_database()`, and the outer test checks the name's pattern before checking it is gone.
