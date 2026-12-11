"""Every metric from a run's saved output and its grades (spec 002, "Metrics" and "Harness")."""

import json
import math
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path

from papyr.evaluation.gold import (
    ANSWERABLE,
    QUOTES_FILE,
    SUMMARY_TYPES,
    TYPES,
    GoldSet,
    Question,
    Quote,
)
from papyr.evaluation.records import Problems, read_jsonl, text
from papyr.evaluation.runs import Answer, Grade, Run
from papyr.evaluation.text import longest_common_run, words

RECALL_KS = (5, 10, 20)
MATCH_SHARE = 0.8  # of a quote's words, in one run of consecutive words, rounded up
POINTS = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}
OVERALL_TYPES = ("single", "multi", "unanswerable")  # multihop has no bars in v1
SUMMARY_OVERALL = ("single", "multi")  # multi-hop summaries stay out, as in the factual rows
# (row name, focus, types, critical questions only): spec 002, Metrics
ROWS: tuple[tuple[str, str, tuple[str, ...], bool], ...] = (
    *((kind, "fact", (kind,), False) for kind in TYPES),
    ("overall", "fact", OVERALL_TYPES, False),
    *((f"summary {kind}", "summary", (kind,), False) for kind in SUMMARY_TYPES),
    ("summary", "summary", SUMMARY_OVERALL, False),
    ("summary critical", "summary", SUMMARY_OVERALL, True),
)

HELDOUT_LOG = "heldout_log.jsonl"

Metric = dict[str, object] | str


def ratio(numerator: float, denominator: int) -> Metric:
    if denominator == 0:
        return "none"
    return {"value": numerator / denominator, "numerator": numerator, "denominator": denominator}


def check_heldout_log(run: Run, gold_dir: Path, problems: Problems) -> None:
    path = gold_dir / HELDOUT_LOG
    if run.manifest.split != "heldout" or not path.exists():
        return
    for _, entry in read_jsonl(path, problems):
        if entry.get("fingerprint") == run.manifest.fingerprint:
            problems.add(
                "",
                f"configuration {run.manifest.fingerprint} already had its held-out report "
                f"(run {text(entry, 'run')}, {text(entry, 'date')})",
            )


def incomplete(report: dict[str, object]) -> str | None:
    """What a report lacks to count as the configuration's held-out measurement, if anything."""
    rows = report["rows"]
    if not isinstance(rows, dict):
        raise TypeError("report rows must be a dict")
    shown = [value for row in rows.values() for value in row.values()]
    if "not computed" in shown:
        return f"recall is not computed (the local {QUOTES_FILE} is needed)"
    if "not graded" in shown:
        return "the answers are not graded yet"
    return None


def record_heldout(run: Run, gold_dir: Path, today: date) -> None:
    if run.manifest.split != "heldout":
        return
    entry = {
        "fingerprint": run.manifest.fingerprint,
        "run": run.manifest.run_id,
        "date": today.isoformat(),
    }
    with (gold_dir / HELDOUT_LOG).open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry) + "\n")


def build(
    run: Run,
    gold: GoldSet,
    quotes: dict[str, Quote] | None,
    grader: str | None,
    grades: dict[str, Grade] | None,
) -> dict[str, object]:
    by_id = {question.id: question for question in gold.questions}
    answers = {answer.id: answer for answer in run.answers}
    questions = tuple(by_id[answer.id] for answer in run.answers)
    recall = _recall_function(gold, quotes, answers)
    rows: dict[str, dict[str, Metric]] = {}
    for name, focus, types, critical_only in ROWS:
        selected = [
            question
            for question in questions
            if question.focus == focus
            and question.type in types
            and (question.critical or not critical_only)
        ]
        rows[name] = _row(selected, answers, run.has_answers(), recall, grades)
    if run.has_answers():
        rows["all answers"] = {"citation_precision": _citation_precision(list(questions), grades)}
    return {
        "run": run.manifest.run_id,
        "split": run.manifest.split,
        "api_mode": run.manifest.api_mode,
        "fingerprint": run.manifest.fingerprint,
        "grader": grader,
        "rows": rows,
        "cost": _cost(run.answers),
        "latency_p95_s": _latency(run),
    }


def _row(
    questions: list[Question],
    answers: dict[str, Answer],
    has_answers: bool,
    recall: Callable[[list[Question], int], Metric],
    grades: dict[str, Grade] | None,
) -> dict[str, Metric]:
    answerable = [question for question in questions if question.type in ANSWERABLE]
    unanswerable = [question for question in questions if question.type == "unanswerable"]
    row: dict[str, Metric] = {}
    if answerable:
        for k in RECALL_KS:
            row[f"recall@{k}"] = recall(answerable, k)
    if not has_answers:
        return row
    if answerable:
        row["correctness"] = _correctness(answerable, answers, grades)
        abstained = sum(answers[question.id].abstained for question in answerable)
        row["false_abstention"] = ratio(abstained, len(answerable))
    if unanswerable:
        abstained = sum(answers[question.id].abstained for question in unanswerable)
        row["abstention"] = ratio(abstained, len(unanswerable))
    row["citation_precision"] = _citation_precision(questions, grades)
    return row


def _correctness(
    questions: list[Question], answers: dict[str, Answer], grades: dict[str, Grade] | None
) -> Metric:
    if grades is None:
        return "not graded"
    points = sum(
        POINTS[grades[question.id].correctness] if answers[question.id].answered else 0.0
        for question in questions
    )
    return ratio(points, len(questions))


def _citation_precision(questions: list[Question], grades: dict[str, Grade] | None) -> Metric:
    if grades is None:
        return "not graded"
    verdicts = [
        supports
        for question in questions
        if question.id in grades
        for supports in grades[question.id].supports.values()
    ]
    return ratio(sum(verdicts), len(verdicts))


def _recall_function(
    gold: GoldSet, quotes: dict[str, Quote] | None, answers: dict[str, Answer]
) -> Callable[[list[Question], int], Metric]:
    if quotes is None or any(item.id not in quotes for item in gold.evidence()):
        return lambda questions, k: "not computed"
    sha_of = {key: paper.sha256 for key, paper in gold.papers.items()}
    quote_words = {evidence_id: words(quote.text) for evidence_id, quote in quotes.items()}

    def best_rank(question: Question, evidence_id: str, paper: str) -> int | None:
        quoted = quote_words[evidence_id]
        needed = math.ceil(MATCH_SHARE * len(quoted))
        ranks = [
            passage.rank
            for passage in answers[question.id].retrieved
            if passage.paper == sha_of[paper]
            and longest_common_run(words(passage.text), quoted) >= needed
        ]
        return min(ranks, default=None)

    found = {
        item.id: best_rank(question, item.id, item.paper)
        for question in gold.questions
        if question.id in answers
        for item in question.evidence
    }

    def recall(questions: list[Question], k: int) -> Metric:
        ranks = [found[item.id] for question in questions for item in question.evidence]
        covered = sum(rank is not None and rank <= k for rank in ranks)
        return ratio(covered, len(ranks))

    return recall


def _cost(answers: Sequence[Answer]) -> dict[str, object]:
    return {
        "per_answer_usd": sum(answer.cost_usd for answer in answers) / len(answers),
        "total_billed_usd": sum(answer.billed_usd for answer in answers),
        "count": len(answers),
    }


def _latency(run: Run) -> Metric:
    """The nearest-rank 95th percentile, from standard-mode runs only."""
    if run.manifest.api_mode != "standard":
        return "not measured"
    latencies = sorted(answer.latency_s for answer in run.answers)
    rank = math.ceil(0.95 * len(latencies))
    return {"value": latencies[rank - 1], "count": len(latencies)}


def lines(report: dict[str, object]) -> list[str]:
    """The report as text for the terminal."""
    out = [
        f"run {report['run']} ({report['split']}, {report['api_mode']}), "
        f"grader {report['grader'] or 'none'}"
    ]
    rows = report["rows"]
    if not isinstance(rows, dict):
        raise TypeError("report rows must be a dict")
    for name, row in rows.items():
        out.append(f"[{name}]")
        out.extend(f"  {metric}: {_show(value)}" for metric, value in row.items())
    cost = report["cost"]
    if not isinstance(cost, dict):
        raise TypeError("report cost must be a dict")
    out.append(
        f"cost per answer: ${cost['per_answer_usd']:.4f} at standard prices; "
        f"billed in total: ${cost['total_billed_usd']:.4f}"
    )
    out.append(f"latency p95: {_show(report['latency_p95_s'])}")
    return out


def _show(value: object) -> str:
    if not isinstance(value, dict):
        return str(value)
    if "denominator" in value:
        numerator = value["numerator"]
        shown = f"{numerator:g}" if isinstance(numerator, float) else str(numerator)
        return f"{value['value']:.3f} ({shown}/{value['denominator']})"
    return f"{value['value']:.1f} s (n={value['count']})"
