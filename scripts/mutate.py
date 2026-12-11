"""Mutation testing for Papyr's security-critical code (`make mutate`, spec 001).

Each mutant names a file, an exact piece of text, its replacement and the tests that should catch
it. For each mutant the script copies the working tree (tracked files plus untracked files git
doesn't ignore) into a temporary directory, runs the named tests there unmutated as a baseline,
applies the mutation in the copy, and runs them again. The live tree is never edited: the live
review_gate.py guards every Bash call, and a mutant left in it would quietly weaken the gate.

A mutant is killed only if the mutated run exits 1 (tests failed) after a passing baseline,
survived if it exits 0, and broken otherwise: a failing baseline, text found zero or several
times, a wrong test path, a collection error, or a run that hits the time limit. A hang counts as
broken, not killed, so `make mutate` fails until a test catches the hang with a limit of its own.
M8 to M11 need PostgreSQL (`make up`); they are chosen so they can't touch the `papyr` database.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ".claude/hooks/review_gate.py"
GATE_TESTS = "tests/hooks/test_review_gate.py"
DB_TESTS = "tests/test_migrations.py"
GOLD_TESTS = "tests/evaluation/test_gold_check.py"
REPORT_TESTS = "tests/evaluation/test_report.py"
MEASURED_TESTS = "tests/evaluation/test_measured_prompts.py"


@dataclass(frozen=True)
class Mutant:
    name: str
    file: str
    find: str
    replace: str
    tests: tuple[str, ...]


MUTANTS = [
    Mutant(
        "M1",  # a READY verdict for any commit counts, not only HEAD's
        GATE,
        "if result and result[1] == head:",
        "if result:",
        (f"{GATE_TESTS}::test_ready_for_an_older_commit_only_is_denied",),
    ),
    Mutant(
        "M2",  # a FIX FIRST verdict for HEAD is ignored
        GATE,
        'if verdicts == {"READY"}:',
        'if "READY" in verdicts:',
        (f"{GATE_TESTS}::test_fix_first_for_head_sticks_after_a_later_ready",),
    ),
    Mutant(
        "M3",  # the OTHER_TARGET check is removed, so --head is allowed
        GATE,
        "if not PLAIN_CREATE.fullmatch(command.strip()) or OTHER_TARGET.search(command):",
        "if not PLAIN_CREATE.fullmatch(command.strip()):",
        (f"{GATE_TESTS}::test_create_not_on_its_own_is_denied_even_after_ready[--head other]",),
    ),
    Mutant(
        "M4",  # PLAIN_CREATE's bare words also accept `&`
        GATE,
        r"""[^\s'\"`$\\;&|<>()*?[~{]+""",
        r"""[^\s'\"`$\\;|<>()*?[~{]+""",
        (f"{GATE_TESTS}::test_create_not_on_its_own_is_denied_even_after_ready[chained]",),
    ),
    Mutant(
        "M5",  # pushed_elsewhere always returns False
        GATE,
        "    if not pushed:\n        return False",
        "    if True:\n        return False",
        (f"{GATE_TESTS}::test_create_is_denied_when_remote_is_ahead_of_head",),
    ),
    Mutant(
        "M6",  # record accepts any agent type, not only code-reviewer
        GATE,
        'if data.get("agent_type") != REVIEWER:',
        'if not data.get("agent_type"):',
        (f"{GATE_TESTS}::test_ready_from_another_agent_is_not_recorded",),
    ),
    Mutant(
        "M7",  # SHELL_QUOTING removes nothing, so quoted words hide a PR command
        GATE,
        r"""SHELL_QUOTING = re.compile(r"\\\n|[\"'\\]|\$(?=')")""",
        r"""SHELL_QUOTING = re.compile(r"(?!x)x")""",
        (f"{GATE_TESTS}::test_disguised_create_without_review_is_denied[quoted subcommand]",),
    ),
    Mutant(
        "M8",  # the fixture migrates the database the URL names, not the one it created
        "tests/conftest.py",
        "migrate(own_url)",
        "migrate(url)",
        # Only the guard example: it doesn't use the session fixture, so the mutated fixture
        # runs only in its nested session, whose URL names the stand-in, never `papyr`.
        (f"{DB_TESTS}::test_session_pointed_at_another_database_leaves_it_untouched",),
    ),
    Mutant(
        "M9",  # the clean-up pattern's underscores behave as in LIKE; still can't match `papyr`
        "scripts/clean_test_dbs.py",
        'PATTERN = re.compile(r"^papyr_(test|guard)_[0-9a-f]{8}$")',
        'PATTERN = re.compile(r"^papyr.(test|guard).[0-9a-f]{8}$")',
        (f"{DB_TESTS}::test_clean_up_drops_leftovers_only",),
    ),
    Mutant(
        "M10",  # the clean-up ignores advisory locks; its pattern still limits it to test databases
        "scripts/clean_test_dbs.py",
        "if row != (True,):",
        "if False:",
        (f"{DB_TESTS}::test_clean_up_skips_a_locked_database_with_no_connection",),
    ),
    Mutant(
        "M11",  # tests create their databases without the advisory lock
        "tests/dbtools.py",
        '    admin.execute("SELECT pg_advisory_lock(hashtext(%s))", (name,))',
        "    pass",
        (f"{DB_TESTS}::test_fixture_holds_its_database_lock",),
    ),
    # Spec 002: the checks that keep paper text out of the repository (Invariant 5) and the
    # held-out split measured once (CLAUDE.md, Prompts).
    Mutant(
        "M12",  # a quote in a committed gold-set file is accepted
        "src/papyr/evaluation/gold.py",
        'if "quote" in record or any("quote" in item for item in objects(record.get("evidence"))):',
        "if False:",
        (f"{GOLD_TESTS}::test_a_broken_gold_set_fails_naming_the_line",),
    ),
    Mutant(
        "M13",  # a question or answer may copy 12 words of a quote
        "src/papyr/evaluation/gold.py",
        "OVERLAP_LIMIT = 12",
        "OVERLAP_LIMIT = 13",
        (f"{GOLD_TESTS}::test_questions_and_answers_must_not_copy_a_quote",),
    ),
    Mutant(
        "M14",  # the held-out log is never read
        "src/papyr/evaluation/report.py",
        'if entry.get("fingerprint") == run.manifest.fingerprint:',
        "if False:",
        (f"{REPORT_TESTS}::test_each_configuration_sees_the_heldout_split_once",),
    ),
    Mutant(
        "M15",  # a run over a subset of its split is accepted
        "src/papyr/evaluation/runs.py",
        "if question.split == split and question.id not in present:",
        "if False:",
        (f"{REPORT_TESTS}::test_a_run_must_be_exactly_its_split",),
    ),
    Mutant(
        "M16",  # a changed measured prompt passes
        "src/papyr/evaluation/measured.py",
        "elif hashlib.sha256(prompt.read_bytes()).hexdigest() != digest:",
        "elif False:",
        (f"{MEASURED_TESTS}::test_a_changed_or_missing_measured_prompt_is_named",),
    ),
    Mutant(
        "M17",  # a measured prompt that was deleted or renamed is skipped
        "src/papyr/evaluation/measured.py",
        'messages.append(f"{where}: {name} no longer exists; measure its replacement")',
        "continue",
        (f"{MEASURED_TESTS}::test_a_changed_or_missing_measured_prompt_is_named",),
    ),
    Mutant(
        "M18",  # words split by a line-end hyphen aren't joined
        "src/papyr/evaluation/text.py",
        'joined = _LINE_END_HYPHEN.sub("", text)',
        "joined = text",
        (f"{GOLD_TESTS}::test_a_quote_split_across_lines_is_found_on_its_page",),
    ),
    Mutant(
        "M19",  # a quote at the top of a committed line is accepted; only evidence is searched
        "src/papyr/evaluation/gold.py",
        'if "quote" in record or any("quote" in item',
        'if any("quote" in item',
        (f"{GOLD_TESTS}::test_a_quote_anywhere_in_a_committed_file_fails",),
    ),
    Mutant(
        "M20",  # the factual type and overall rows count summary questions too
        "src/papyr/evaluation/report.py",
        "if question.focus == focus\n",
        'if (question.focus == focus or focus == "fact")\n',
        (
            f"{REPORT_TESTS}::test_summaries_have_their_own_rows_and_stay_out_of_the_factual_ones",
            f"{REPORT_TESTS}::test_summaries_stay_out_of_the_factual_recall_and_abstention",
        ),
    ),
    Mutant(
        "M21",  # a summary question of type unanswerable is accepted
        "src/papyr/evaluation/gold.py",
        'if question.focus == "summary" and question.type not in SUMMARY_TYPES:',
        "if False:",
        (f"{GOLD_TESTS}::test_a_broken_gold_set_fails_naming_the_line",),
    ),
    Mutant(
        "M22",  # the summary critical row counts every summary, critical or not
        "src/papyr/evaluation/report.py",
        "and (question.critical or not critical_only)",
        "and True",
        (f"{REPORT_TESTS}::test_summaries_have_their_own_rows_and_stay_out_of_the_factual_ones",),
    ),
]


def load(path: Path) -> list[Mutant]:
    return [
        Mutant(m["name"], m["file"], m["find"], m["replace"], tuple(m["tests"]))
        for m in json.loads(path.read_text())
    ]


def copy_tree(repo: Path, target: Path) -> None:
    """Copies tracked files plus untracked files git doesn't ignore."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=repo,
        capture_output=True,
        check=True,
    ).stdout.decode()
    for name in filter(None, listed.split("\0")):
        source = repo / name
        if source.is_file():  # a tracked file deleted in the working tree is skipped
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / name)


def run_tests(copy: Path, tests: tuple[str, ...], timeout: float) -> int | None:
    """pytest's exit code, or None if it hit the time limit (its process group is killed)."""
    process = subprocess.Popen(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests],
        cwd=copy,
        # No bytecode cache: Python checks a .pyc against the source's mtime (in whole seconds)
        # and size, so a same-length mutation written within a second of the baseline would run
        # the baseline's stale bytecode and survive.
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        return process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    finally:
        # Always, so a hung run, or children a finished run left behind, stop too.
        kill_group(process.pid)
        process.wait()


def kill_group(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pid, signal.SIGKILL)


def evaluate(repo: Path, mutant: Mutant, timeout: float) -> str:
    copy = Path(tempfile.mkdtemp(prefix="papyr-mutant-"))
    try:
        copy_tree(repo, copy)
        baseline = run_tests(copy, mutant.tests, timeout)
        if baseline != 0:
            return describe_broken("the baseline", baseline)
        target = (copy / mutant.file).resolve()
        if not target.is_relative_to(copy.resolve()):
            return f"broken ({mutant.file} is outside the repository)"
        text = target.read_text() if target.is_file() else ""
        count = text.count(mutant.find)
        if count != 1:
            return f"broken (its text occurs {count} times in {mutant.file})"
        target.write_text(text.replace(mutant.find, mutant.replace))
        result = run_tests(copy, mutant.tests, timeout)
        if result == 1:
            return "killed"
        if result == 0:
            return "survived"
        return describe_broken("the mutated run", result)
    finally:
        shutil.rmtree(copy, ignore_errors=True)


def describe_broken(run: str, code: int | None) -> str:
    if code is None:
        return f"broken ({run} hit the time limit)"
    return f"broken ({run} exited {code})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--mutants", type=Path, help="a JSON list of mutants")
    parser.add_argument("--timeout", type=float, default=300.0, help="seconds per test run")
    args = parser.parse_args(argv)
    mutants = load(args.mutants) if args.mutants else MUTANTS
    failed = False
    for mutant in mutants:
        outcome = evaluate(args.repo.resolve(), mutant, args.timeout)
        print(f"{mutant.name}: {outcome}", flush=True)
        failed = failed or outcome != "killed"
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
