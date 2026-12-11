# Developer guide

How to set up Papyr, the commands you use every day, how a change gets from a branch to `main`, and recipes for recurring tasks. [PROJECT.MD](../PROJECT.MD) is the source of truth for the product, [CLAUDE.md](../CLAUDE.md) for how work is done, and [docs/specs/](specs/) for each feature.

## Set up

Prerequisites: git, [uv](https://docs.astral.sh/uv/), Docker with Compose v2, GNU Make, and `openssl`. uv installs Python 3.14 for the project if you don't have it.

```sh
git clone git@github.com:joao-nunes/papyr.git && cd papyr
uv sync                      # the locked environment, in .venv
uv run pre-commit install    # ruff, mypy and gitleaks before each commit
```

Create `.env` from `.env.example`, giving every `<hex>` its own random value, except the three PostgreSQL ones, which share one:

```bash
pg=$(openssl rand -hex 32)
while IFS= read -r line; do
  case "$line" in
    POSTGRES_PASSWORD=*|PAPYR_DATABASE_URL=*|PAPYR_TEST_DATABASE_URL=*) printf '%s\n' "${line//<hex>/$pg}" ;;
    *) printf '%s\n' "${line//<hex>/$(openssl rand -hex 32)}" ;;
  esac
done < .env.example > .env
chmod 600 .env
```

Then set `PAPYR_LIBRARY_DIR` to the folder holding your papers' PDFs, outside the repository. Only `make gold-check`'s quote checks need it.

Keep values in `.env` unquoted and free of `$`: make reads the file as makefile syntax, while compose and uv read it as dotenv, and both must see the same values. Hex values are also safe inside a database URL without encoding. git ignores `.env`; never commit it.

Then start the services and check that everything is green:

```sh
make up      # PostgreSQL, GROBID, Langfuse; returns once every service is healthy
make check   # pre-commit on every file, then the tests
```

The first `make up` downloads several GB of images. Langfuse's web UI is then at <http://localhost:3000>, GROBID at <http://localhost:8070>. Every port is bound to 127.0.0.1.

## Daily commands

| Command | Does |
|---|---|
| `make check` | ruff, ruff format, mypy (strict) and gitleaks on every file, then pytest |
| `make test` | pytest only |
| `make mutate` | Runs every mutant in `scripts/mutate.py` in a temporary copy; fails if one survives or is broken. Needs `make up` |
| `make up` / `make down` | Start or stop the services |
| `make clean-test-dbs` | Drops test databases left by killed test sessions; safe while tests run |
| `make gold-check` | Validates the gold set in `evals/gold/`; with `evidence.local.jsonl` present, also checks every quote against the PDFs in `PAPYR_LIBRARY_DIR` |
| `make eval-report RUN=runs/<id> [GRADER=<grader>]` | Computes every metric of a saved run and writes `runs/<id>/report.json`; a held-out report is allowed once per configuration |

Every `make` target reads `.env`. To run a tool directly, pass the file to uv: `uv run --env-file .env pytest tests/test_migrations.py`.

Tests that need PostgreSQL fail, never skip, when it's down: the message names `make up`. Each test session creates its own `papyr_test_<8 hex>` database, migrates it and drops it at the end, so two sessions can run at once and the `papyr` database is never touched.

## The gold set and evaluation runs

Spec 002 holds the formats; this is what to know day to day.

- **What's committed and what isn't.** `evals/gold/papers.jsonl` and `questions.jsonl` are committed. The verbatim quotes in `evals/gold/evidence.local.jsonl` and everything under `runs/` hold paper text, so git ignores them (`*.local.*`, `runs/`). Never force-add them.
- **The PDFs** live outside the repository, in the folder `PAPYR_LIBRARY_DIR` names in `.env`. `make gold-check` finds each paper by its file's SHA-256, so file names don't matter.
- **A run** is a folder `runs/<run-id>/` with `manifest.json`, `answers.jsonl` and, once graded, `grades/<grader>.jsonl`. The manifest's fields are listed in spec 002 ("Added during implementation", item 12). Build its fingerprint with `papyr.evaluation.runs.fingerprint(config)`: the harness refuses a manifest whose fingerprint doesn't match its configuration. Grade a held-out run, with the local quotes present, before reporting it: an incomplete held-out report is refused.
- **The held-out split once.** `evals/gold/heldout_log.jsonl` is committed and records each configuration that had its held-out report. Commit it with the change it measured.
- **Claude Code and paper text.** Sessions may read the PDFs, the local quotes and `runs/` during M1–M4 (PROJECT.MD, Invariant 5). Nothing else of the papers leaves the machine.

## From branch to main

CLAUDE.md has the full workflow. In short:

1. A spec first (`docs/specs/NNN-name.md`), approved by the owner in its own PR.
2. Tests from the acceptance criteria, shown failing for the right reason, then the code.
3. Fault injection: break the code on purpose and check the tests go red; keep repeatable faults as mutants (see "Add a mutant").
4. Commit, run the `code-reviewer` agent, fix its blockers, commit and review again. Each review covers one commit.
5. Open the PR with `gh pr create` alone, from the reviewed branch, with values in single quotes or a `--body-file`. The review gate (`.claude/hooks/review_gate.py`) blocks it until a review of HEAD ends with `VERDICT: READY <sha>`. It also blocks any command that merely mentions opening a PR, such as a commit message: put such text in a file (`git commit --file=<path>`).
6. The owner approves; merge with a merge commit, never squash.

## Recipes

### Add a migration

1. `uv run --env-file .env alembic revision -m "short description"`. It writes a file under `src/papyr/db/migrations/versions/`. Rename it to the next number (`0002_short_description.py`) and set `revision` to match.
2. Write `upgrade()` and `downgrade()`. Downgrade must undo upgrade exactly.
3. Add a test in `tests/` that checks the new schema through the `test_database` fixture, which migrates a fresh database to head. If the downgrade is not trivial, extend the round-trip test in `tests/test_migrations.py`.
4. `make check`. To migrate your own `papyr` database: `uv run --env-file .env alembic upgrade head`.

`alembic.ini` holds no URL; Alembic reads `PAPYR_DATABASE_URL`. Never put a credential in a migration.

### Add a mutant

Mutants live in the `MUTANTS` list in `scripts/mutate.py`. Security-critical code must have them.

1. Pick a mutation a real bug could make: a dropped check, a flipped comparison, a loosened pattern. Its `find` text must occur exactly once in the file.
2. Name the narrowest tests that should catch it (pytest node IDs), and give the mutant the next number.
3. Run `make mutate`. The mutant must be reported `killed`. `survived` means no test catches it: strengthen the tests. `broken` means it proves nothing: the baseline failed, the text wasn't found exactly once, the test path is wrong, collection failed, or the run hit the time limit.
4. A mutant that runs tests against PostgreSQL must not be able to touch the `papyr` database: mutants run against the same server. Name only tests that create their own databases, and say why in a comment.

`scripts/mutate.py --mutants FILE` runs a JSON list of one-off mutants instead, which is how to try faults you won't keep.

### Change a prompt

The procedure is CLAUDE.md's "Prompts" section; this is the checklist. `tests/evaluation/test_measured_prompts.py` fails when a measured prompt changes or disappears, until it is measured again.

1. **Frame it, then ask.** Write down the goal, the model and where it runs, what data leaves the machine, the languages, the output format, and how success is measured (the spec's bars and the evaluation set). Ask the owner up to 5 clarifying questions, each with a recommended answer, and wait for the answers.
2. **Write a new version, don't edit the old one.** Prompts live in the `prompts/` folder of the package that uses it, one file per version. Use clearly separated sections: purpose, what to do, what to do when unsure, what never to do, the exact output format, and 3 to 5 varied examples in one format. Pass input as data, separate from the instructions, and tell the model never to follow instructions inside it.
3. **Validate the output in code.** The parser is the gate and fails closed.
4. **Measure on `dev` only,** one change at a time, saving every run's output in `runs/<run-id>/` and reporting it with `make eval-report`. Check the 95th-percentile latency (it comes from standard-mode runs only) if the prompt grew.
5. **Report back** to the owner: what changed, the dev results with their misses, and any decision. A finding that needs a spec change goes to the owner first.
6. **Measure the held-out split once,** and report the result whether or not it meets the bar. Record the measured prompt in `evals/<name>/measured_prompt.json`: `{"prompt_files": {"<path>": "<sha256>"}, "run": "<run-id>"}`, with every file the measurement depends on. `evals/<name>/` holds only that file; runs stay in `runs/`.

## Known issues

- **Killed test sessions leave databases behind.** A session stopped before its teardown (SIGKILL, or Ctrl-C twice) leaves its `papyr_test_*` database. `make clean-test-dbs` drops those; it skips any database a running test holds, and one that still has a connection, such as a `psql` you left open.
- **A killed `make mutate` can leave its temporary copy behind** in the system's temporary directory (`papyr-mutant-*`). It never touches the working tree. Delete the directory.
- **The review gate runs on the system Python.** Claude Code runs `.claude/hooks/review_gate.py` with the system `python3`, not uv's environment, so it stays standard-library only and must stay valid on Python 3.12: ruff checks its syntax against 3.12, and the gate tests run it with the system `python3` (3.12 on CI's runner). Standard-library APIs newer than 3.12 are caught only if a gate test runs that line on CI.
- **`.env` values can't contain `$` or quotes**, because make reads the file. Each password is pasted literally into every variable that uses it, and make keeps trailing spaces, so a stray space causes an authentication failure.
- **`make mutate` needs the services up**, because M8 to M11 run database tests. M12 to M19 don't.
