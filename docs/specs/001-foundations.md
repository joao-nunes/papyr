# 001 — Foundations (M0)

Status: draft, awaiting the owner's approval. No code is written until it's approved.

Milestone: M0 in [PROJECT.MD](../../PROJECT.MD#milestones).

## Goal

Make every later milestone cheap to build and safe to change. After M0, a change can be written test-first, checked by one command locally and in CI, and run against the real services. The reviewer judges it against Papyr's own invariants, not the old project's.

M0 adds no product behaviour: no ingestion, retrieval or answering.

## Scope

1. **Repository skeleton:** a Python package at `src/papyr/`, tests at `tests/`, managed by uv with a committed `uv.lock`.
2. **Checks:** ruff (lint and format), mypy strict and pytest, run by `make check`, by pre-commit before each commit, and by CI on every pull request.
3. **Services:** one `compose.yaml` that starts PostgreSQL with pgvector, GROBID and Langfuse, each with a health check, every port bound to `127.0.0.1` only.
4. **Database foundations:** a migration tool, a first migration that enables the `vector` extension, and a pytest fixture that gives tests a fresh, fully migrated PostgreSQL test database.
5. **Mutation testing:** `scripts/mutate.py`, run by `make mutate`, with mutants for the review gate.
6. **Tests for the review gate** (`.claude/hooks/review_gate.py`), which has none today.
7. **The reviewer and the spec self-check adapted to Papyr:** the old project's checks replaced by PROJECT.MD's six invariants.
8. **`docs/developer-guide.md`:** setup, daily commands, the review-and-PR workflow, and the recipes CLAUDE.md links to, including "Change a prompt".
9. **`.gitignore` and `.env.example`.**

### Not in scope

- Any table beyond what the first migration needs. Papers, passages and the rest arrive with M2.
- The cost ledger and the LLM client (M4), the gold set and the evaluation harness (M1).
- The mechanism that fails a test when a measured prompt changes (CLAUDE.md, "Where prompts live"). It needs the evaluation folders from M1. The guide's "Change a prompt" recipe documents the procedure now and names M1 as where its test lands.
- Choosing the embedding model, the generation model or GROBID's final variant. Those are measured in M2–M4.

## Decisions already made

| Decision | Source |
|---|---|
| uv, ruff, mypy strict, pytest, pre-commit, GitHub Actions pinned to commit SHAs | PROJECT.MD, Stack; CLAUDE.md, Git and GitHub |
| PostgreSQL with pgvector, in Docker; tests use a real PostgreSQL test database | PROJECT.MD, Storage; CLAUDE.md, Tests |
| GROBID in Docker | PROJECT.MD, Components and seams |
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

Settled while drafting: the review gate's `"onFailure": "block"` key exists. The Claude Code settings schema (bundled with Claude Code 2.1.341) defines it: with `block`, a hook that fails to start, times out or exits with a code other than 0 or 2 blocks the tool call. That closes one of PR #1's known limitations.

## Design
### Layout

```
pyproject.toml   uv.lock   Makefile   compose.yaml   .env.example   .gitignore
.pre-commit-config.yaml   .github/workflows/ci.yml
src/papyr/__init__.py
src/papyr/db/migrations/          # first migration: CREATE EXTENSION vector
tests/conftest.py                 # the test-database fixture
tests/test_migrations.py
tests/hooks/test_review_gate.py
tests/scripts/test_mutate.py
scripts/mutate.py
docs/developer-guide.md
```

### Make targets

| Target | Does |
|---|---|
| `make check` | `ruff check`, `ruff format --check`, `mypy`, `pytest`; exits non-zero if any fails |
| `make test` | `pytest` only |
| `make mutate` | Runs every mutant; exits non-zero if any survives |
| `make up` / `make down` | `docker compose up --wait` / `docker compose down` |
### Services

- **PostgreSQL with pgvector**, holding two databases: `papyr` for use and `papyr_test` for tests.
- **GROBID**, with its `/api/isalive` health endpoint.
- **Langfuse v3**: its web app and worker, plus the ClickHouse, Redis, MinIO and PostgreSQL it needs, with `/api/public/health` as its health check.
- Every published port is bound to `127.0.0.1`, so nothing is reachable from the network.
- Passwords and Langfuse's keys come from a `.env` file that git ignores. `.env.example` lists every variable with a placeholder, and the guide says how to generate real values.

### Test database

A session-scoped pytest fixture drops and recreates `papyr_test`, runs every migration, and hands tests a connection. It reads its URL from `PAPYR_TEST_DATABASE_URL`, defaulting to the compose service. If PostgreSQL isn't reachable, the tests that need it fail with a message naming `make up`. They don't skip, because a skipped database test hides a broken migration.

### Mutation testing

`scripts/mutate.py` holds a list of mutants. Each names a file, an exact piece of text, its replacement and the tests that should catch it. For each mutant, the script:

1. checks the text occurs exactly once (otherwise it reports the mutant as broken and fails);
2. writes the mutated file;
3. runs the named tests;
4. restores the original file, always, even if the tests crash or the run is interrupted;
5. records the mutant as killed (tests failed) or survived (tests passed).

It prints one line per mutant and exits non-zero if any mutant survived or was broken.

M0's mutants, all in `review_gate.py`:

| # | Mutation | Caught by |
|---|---|---|
| M1 | A READY verdict for any commit counts, not only HEAD's | AC4 example "READY for an older commit only" (its transcript also mentions HEAD's SHA, so the quick skip in `verdicts_for` doesn't hide the mutant) |
| M2 | A FIX FIRST verdict for HEAD is ignored | AC4 example "READY and FIX FIRST for HEAD" |
| M3 | The `OTHER_TARGET` check is removed, so `--head` is allowed | AC4 example "`--head other`" |
| M4 | `PLAIN_CREATE`'s bare words also accept `&` | AC4 example "chained" (`gh pr create --title 'x' && git push`) |
| M5 | `pushed_elsewhere` always returns False | AC4 example "remote ahead of HEAD" |
| M6 | `record` accepts any agent type, not only `code-reviewer` | AC5 example "another agent's verdict" |

### Reviewer and spec self-check

In `.claude/agents/code-reviewer.md`:

- Pass 2 item 1 becomes "Papyr's invariants" and lists PROJECT.MD's six by name: grounded citations, untrusted model output, hard spending limits, no paid API in tests, papers stay on the machine, no secrets in code, logs or traces. The `EventLog`, Tier 0 and CSP lines are removed. It keeps "no credentials in migrations".
- Pass 1 item 1 drops "timezone mistakes (UTC in the API; calendar days never converted)". In its place: "time read from the system clock instead of the injected clock" (CLAUDE.md, Tests).
- The smell section's "auth, Tier 0 handling, the hosted gateway and its client" becomes "the LLM client and its budget guard, citation checking, and migrations".
- "ruff, mypy, Prettier or ESLint" becomes "ruff or mypy", since Papyr has no JavaScript yet.

In `.claude/skills/spec-self-check/SKILL.md`, the examples "a fixed number of days in place of calendar months" and "privacy tiers" become Papyr ones: "a citation that names the right paper but the wrong page" and "spending limits".

In `CLAUDE.md`, "Prompts" step 1, "the data's tier" becomes "what data leaves the machine". CLAUDE.md is the owner's file, so this one change is listed for the owner to approve here.

### CI

One GitHub Actions workflow on every pull request and push to `main`. It runs `uv sync --locked` and `make check`, with a PostgreSQL-with-pgvector service container for the database tests. Every action is pinned to a commit SHA, with the version in a comment. The owner then makes its job a required check on `main`.

## Acceptance criteria

**AC1 — One command checks everything.** On a fresh clone with services up:
- `make check` exits 0.
- Adding `def f(x): return x` to `src/papyr/__init__.py` makes `make check` exit non-zero, because mypy strict rejects the missing annotations.
- Adding `import os` unused makes it exit non-zero, from ruff.

**AC2 — Services start healthy, on localhost only.**
- `make up` exits 0 only once PostgreSQL, GROBID and Langfuse all report healthy.
- `docker compose ps --format json` shows every published port on `127.0.0.1`, none on `0.0.0.0`.
- Langfuse's web UI answers on `http://127.0.0.1:<its port>`.

**AC3 — Migrations run on a real database.**
- After the fixture runs, `SELECT extname FROM pg_extension WHERE extname = 'vector'` returns one row in `papyr_test`.
- Downgrading to the base revision removes the extension, so the query returns no rows. Upgrading again restores it.
- With PostgreSQL stopped, `make test` fails, and its output names `make up`. It doesn't pass by skipping.

**AC4 — The review gate decides correctly.** Each example runs the hook's `check` mode the way Claude Code does (JSON on stdin) in a temporary git repository, and asserts the whole result: allowed (exit 0, no output) or denied (exit 0, a `deny` decision whose reason contains the quoted words).

| Command | Reviews recorded | Expected |
|---|---|---|
| `git status` | none | Allowed |
| `gh pr create --title 'x' --body-file b.md` | READY for HEAD | Allowed |
| same | none | Denied: "hasn't passed" |
| same | READY for an older commit only, in a transcript that also mentions HEAD's SHA elsewhere | Denied: "hasn't passed" |
| same | READY and FIX FIRST for HEAD | Denied: "FIX FIRST" |
| `gh pr create --title 'x' && git push` (chained) | READY for HEAD | Denied: "on its own" |
| `cd sub && gh pr create --title 'x'` | READY for HEAD | Denied: "on its own" |
| `gh pr create --head other --title 'x'` | READY for HEAD | Denied: "on its own" |
| `git commit -m "then gh pr create"` | READY for HEAD | Denied: "only mentions opening a PR" |
| `gh api repos/o/r/pulls -f title=x` | READY for HEAD | Denied: "on its own" |
| `gh pr create --title 'x'`, with the remote branch ahead of HEAD (remote ahead of HEAD) | READY for HEAD | Denied: "remote has commits" |
| `gh pr create --title 'x'`, run outside a git repository | none | Denied: "failed while checking" |

**AC5 — The gate records only the reviewer.**
- After `record` runs for a `code-reviewer` transcript ending `VERDICT: READY <HEAD>`, `check` allows `gh pr create --title 'x'`.
- After `record` runs for another agent's transcript with the same verdict (another agent's verdict), `check` denies it with "hasn't passed".

**AC6 — Mutation testing catches what it should, and never leaves a mutant behind.**
- `make mutate` reports M1–M6 as killed and exits 0.
- With a mutant whose tests can't catch it (a mutation in a comment), `mutate.py` reports it as survived and exits non-zero.
- With a mutant whose text occurs twice in the file, it reports the mutant as broken and exits non-zero, and doesn't edit the file.
- After every run above, including one where the test command crashes, `git status --porcelain` is empty: each mutated file is byte-for-byte the original.

**AC7 — The reviewer checks Papyr's invariants.**
- `git grep -n -i -e 'EventLog' -e 'Tier 0' -e 'CSP' -e 'gateway' -e 'calendar' -e 'privacy tier' -e 'Prettier' -e "data's tier" -- .claude CLAUDE.md` prints nothing.
- The reviewer's Pass 2 item 1 names all six PROJECT.MD invariants.

**AC8 — CI runs the same checks.** A pull request runs the workflow, and it passes. Every `uses:` line ends in a 40-character commit SHA. An unannotated function pushed to a branch makes the workflow fail.

**AC9 — No secrets or local files get committed.** `.gitignore` covers `.env`, `__pycache__/`, `.venv/`, `.mypy_cache/`, `.ruff_cache/`, `.pytest_cache/` and the PDF library folder. `.env.example` holds placeholders only. After `make up` and `make check`, `git status --porcelain` is empty.

**AC10 — The developer guide gets someone from clone to green.** Following `docs/developer-guide.md` on a fresh clone (install the prerequisites, create `.env`, `make up`, `make check`) ends with `make check` exiting 0. The guide has the recipes "Add a migration", "Add a mutant" and "Change a prompt", plus a "Known issues" section.

### What isn't tested, and why

- `compose.yaml`, the Makefile and the CI workflow: AC2 and AC8 check them by running them, and a unit test would only repeat their text.
- The developer guide: AC10 is checked by following it once on a fresh clone.

## Open questions

None. All eight questions of the first draft were answered by the owner on 2026-12-10 and moved to the decisions table.

## Added during implementation

Nothing yet. Anything decided while building M0 goes here for the owner's review.
