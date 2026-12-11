"""A run's saved output and its grades (spec 002, "Run format"), with the harness's guards."""

import hashlib
import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from papyr.evaluation.gold import GoldSet
from papyr.evaluation.records import (
    Field,
    JsonObject,
    Problems,
    check,
    integer,
    number,
    objects,
    read_jsonl,
    text,
)

MANIFEST_FIELDS = (
    Field("run_id", "str"),
    Field("split", "str", ("dev", "heldout")),
    Field("created", "str"),
    Field("commit", "str"),
    Field("api_mode", "str", ("batch", "standard")),
    Field("config", "object"),
    Field("fingerprint", "str"),
)
ANSWER_FIELDS = (
    Field("id", "str"),
    Field("retrieved", "list"),
    Field("answer", "str", nullable=True),
    Field("abstained", "bool"),
    Field("citations", "list"),
    Field("cost_usd", "number"),
    Field("billed_usd", "number"),
    Field("latency_s", "number"),
)
PASSAGE_FIELDS = (
    Field("rank", "int"),
    Field("paper", "str"),
    Field("page_start", "int"),
    Field("page_end", "int"),
    Field("text", "str"),
)
CITATION_FIELDS = (
    Field("index", "int"),
    Field("paper", "str"),
    Field("page", "int"),
    Field("passage", "str"),
    Field("claim", "str"),
)
GRADE_FIELDS = (
    Field("id", "str"),
    Field("correctness", "str", ("correct", "partial", "incorrect")),
    Field("citations", "list"),
)
GRADED_CITATION_FIELDS = (Field("index", "int"), Field("supports", "bool"))


def fingerprint(config: Mapping[str, object]) -> str:
    """The configuration's fingerprint: what makes two runs the same measured change."""
    canonical = json.dumps(config, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Manifest:
    run_id: str
    split: str
    api_mode: str
    fingerprint: str


@dataclass(frozen=True)
class Passage:
    rank: int
    paper: str
    text: str


@dataclass(frozen=True)
class Answer:
    id: str
    retrieved: tuple[Passage, ...]
    answered: bool  # has an answer and didn't abstain
    abstained: bool
    citations: tuple[int, ...]
    cost_usd: float
    billed_usd: float
    latency_s: float


@dataclass(frozen=True)
class Grade:
    correctness: str
    supports: dict[int, bool]


@dataclass(frozen=True)
class Run:
    path: Path
    manifest: Manifest
    answers: tuple[Answer, ...]

    def has_answers(self) -> bool:
        """False for a retrieval-only run (M3), which neither answers nor abstains."""
        return any(answer.answered or answer.abstained for answer in self.answers)


def load_run(path: Path, gold: GoldSet, problems: Problems) -> Run | None:
    """Read a run, refusing it unless its questions are exactly its split's (spec 002, AC5)."""
    manifest = _manifest(path / "manifest.json", problems)
    answers = [
        answer
        for where, record in read_jsonl(path / "answers.jsonl", problems)
        if (answer := _answer(where, record, problems)) is not None
    ]
    if manifest is None or problems.items:
        return None
    _check_split(manifest.split, [answer.id for answer in answers], gold, problems)
    return None if problems.items else Run(path, manifest, tuple(answers))


def _manifest(path: Path, problems: Problems) -> Manifest | None:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        problems.add("", f"can't read {path.name} ({error})")
        return None
    if not isinstance(record, dict) or not check(record, MANIFEST_FIELDS, path.name, problems):
        return None
    config = record["config"]
    if fingerprint(config) != record["fingerprint"]:
        problems.add("", f"{path.name}'s fingerprint doesn't match its configuration")
        return None
    return Manifest(
        text(record, "run_id"),
        text(record, "split"),
        text(record, "api_mode"),
        text(record, "fingerprint"),
    )


def _answer(where: str, record: JsonObject, problems: Problems) -> Answer | None:
    valid = check(record, ANSWER_FIELDS, where, problems)
    passages = objects(record.get("retrieved"))
    citations = objects(record.get("citations"))
    for kind, items, fields in (
        ("retrieved", passages, PASSAGE_FIELDS),
        ("citations", citations, CITATION_FIELDS),
    ):
        for position, item in enumerate(items, 1):
            valid = check(item, fields, f"{where}: {kind} {position}", problems) and valid
    if not valid:
        return None
    abstained = record["abstained"] is True
    return Answer(
        id=text(record, "id"),
        retrieved=tuple(
            Passage(integer(item, "rank"), text(item, "paper"), text(item, "text"))
            for item in passages
        ),
        answered=record["answer"] is not None and not abstained,
        abstained=abstained,
        citations=tuple(sorted(integer(item, "index") for item in citations)),
        cost_usd=number(record, "cost_usd"),
        billed_usd=number(record, "billed_usd"),
        latency_s=number(record, "latency_s"),
    )


def _check_split(split: str, ids: list[str], gold: GoldSet, problems: Problems) -> None:
    by_id = {question.id: question for question in gold.questions}
    for qid, count in Counter(ids).items():
        if count > 1:
            problems.add("", f"{qid} appears twice in answers.jsonl")
    for qid in dict.fromkeys(ids):
        if qid not in by_id:
            problems.add("", f"{qid} isn't in the gold set")
        elif by_id[qid].split != split:
            problems.add("", f"the run is {split!r} but {qid} is in {by_id[qid].split!r}")
    present = set(ids)
    for question in gold.questions:
        if question.split == split and question.id not in present:
            problems.add("", f"the {split!r} run is missing {question.id}")


def choose_grader(run: Run, named: str | None, problems: Problems) -> str | None:
    """The grader whose grades the report uses, or None when the run has no grades."""
    available = sorted(path.stem for path in (run.path / "grades").glob("*.jsonl"))
    if named is not None:
        if named not in available:
            problems.add("", f"no grades/{named}.jsonl in the run")
        return named
    if len(available) > 1:
        problems.add("", f"several grades files ({', '.join(available)}); choose one with --grader")
        return None
    return available[0] if available else None


def load_grades(run: Run, grader: str, problems: Problems) -> dict[str, Grade]:
    """A grader's grades, refused unless they cover exactly the run's answered questions."""
    name = f"grades/{grader}.jsonl"
    grades: dict[str, Grade] = {}
    for where, record in read_jsonl(run.path / "grades" / f"{grader}.jsonl", problems):
        where = f"grades/{where}"
        cited = objects(record.get("citations"))
        valid = check(record, GRADE_FIELDS, where, problems)
        for position, item in enumerate(cited, 1):
            valid = (
                check(item, GRADED_CITATION_FIELDS, f"{where}: citation {position}", problems)
                and valid
            )
        if not valid:
            continue
        qid = text(record, "id")
        if qid in grades:
            problems.add(where, f"a second grade for {qid}")
            continue
        grades[qid] = Grade(
            text(record, "correctness"),
            {integer(item, "index"): item["supports"] is True for item in cited},
        )
    if problems.items:
        return {}
    answered = {answer.id: answer for answer in run.answers if answer.answered}
    for qid in grades:
        if qid not in answered:
            problems.add("", f"{name} grades {qid}, which has no answer")
    for qid, answer in answered.items():
        if qid not in grades:
            problems.add("", f"{name} has no grade for {qid}")
        elif sorted(grades[qid].supports) != list(answer.citations):
            problems.add(
                "",
                f"{name} grades citations {sorted(grades[qid].supports)} of {qid}, "
                f"but the answer has {list(answer.citations)}",
            )
    return {} if problems.items else grades
