"""`make gold-check` and `make eval-report` (spec 002)."""

import argparse
import json
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path

from papyr.evaluation import gold, report
from papyr.evaluation.records import Problems
from papyr.evaluation.runs import choose_grader, load_grades, load_run

DEFAULT_GOLD = Path("evals/gold")


def main(argv: Sequence[str], *, now: Callable[[], datetime], environ: Mapping[str, str]) -> int:
    parser = argparse.ArgumentParser(prog="papyr.evaluation")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("gold-check", help="validate the gold set")
    check.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    check.add_argument(
        "--committed", action="store_true", help="check only the committed files, as CI does"
    )
    evaluate = commands.add_parser("eval-report", help="compute a run's metrics")
    evaluate.add_argument("run", type=Path)
    evaluate.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    evaluate.add_argument("--grader", default=None)
    args = parser.parse_args(argv)
    if args.command == "gold-check":
        library = environ.get("PAPYR_LIBRARY_DIR") or None
        return gold_check(args.gold, args.committed, Path(library) if library else None)
    return eval_report(args.run, args.gold, args.grader, now)


def gold_check(gold_dir: Path, committed_only: bool, library: Path | None) -> int:
    problems = Problems()
    gold_set = gold.load(gold_dir, problems)
    quotes = None if committed_only else gold.load_quotes(gold_dir, problems)
    if committed_only:
        summary = "quotes checked: not run (--committed)"
    elif quotes is None:
        summary = f"quotes checked: not run (no {gold.QUOTES_FILE})"
    else:
        checked = gold.check_quotes(gold_set, quotes, library, problems)
        summary = f"quotes checked: {checked}/{len(gold_set.evidence())}"
    for problem in problems.items:
        print(f"error: {problem}")
    for line in [*gold.mix(gold_set), summary]:
        print(line)
    return 1 if problems.items else 0


def eval_report(
    run_dir: Path, gold_dir: Path, grader: str | None, now: Callable[[], datetime]
) -> int:
    problems = Problems()
    gold_set = gold.load(gold_dir, problems)
    if problems.items:
        return _refuse(["the gold set has problems; run make gold-check", *problems.items])
    quotes = gold.load_quotes(gold_dir, problems)
    run = load_run(run_dir, gold_set, problems)
    if run is None:
        return _refuse(problems.items)
    chosen = choose_grader(run, grader, problems)
    grades = load_grades(run, chosen, problems) if chosen and not problems.items else None
    report.check_heldout_log(run, gold_dir, problems)
    if problems.items:
        return _refuse(problems.items)
    result = report.build(run, gold_set, quotes, chosen, grades)
    if run.manifest.split == "heldout" and (missing := report.incomplete(result)):
        # A held-out report is final (spec 002, Harness), so an incomplete one would waste it.
        return _refuse([f"a held-out report must be complete, but {missing}"])
    (run_dir / "report.json").write_text(json.dumps(result, indent=2) + "\n")
    report.record_heldout(run, gold_dir, now().date())
    for line in report.lines(result):
        print(line)
    return 0


def _refuse(problems: Sequence[str]) -> int:
    for problem in problems:
        print(f"refused: {problem}")
    return 1
