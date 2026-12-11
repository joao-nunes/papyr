"""The gold set and its validator (spec 002, "Files" and "Validator")."""

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from papyr.evaluation import pdf
from papyr.evaluation.records import (
    Field,
    JsonObject,
    Problems,
    check,
    integer,
    objects,
    read_jsonl,
    text,
)
from papyr.evaluation.text import contains, longest_common_run, words

SPLITS = ("dev", "heldout", "unassigned")
TYPES = ("single", "multi", "multihop", "unanswerable")
ANSWERABLE = ("single", "multi", "multihop")
FOCUSES = ("fact", "summary")
SUMMARY_TYPES = ("single", "multi", "multihop")
OVERLAP_LIMIT = 12  # words a committed question or answer may not share with a quote

QUOTES_FILE = "evidence.local.jsonl"
QUOTE = frozenset({"quote"})
_SHA256 = re.compile(r"[0-9a-f]{64}")

PAPER_FIELDS = (
    Field("paper", "str"),
    Field("sha256", "str"),
    Field("doi", "str", nullable=True),
    Field("title", "str"),
    Field("year", "int", nullable=True),
)
QUESTION_FIELDS = (
    Field("id", "str"),
    Field("split", "str", SPLITS),
    Field("type", "str", TYPES),
    Field("focus", "str", FOCUSES),
    Field("status", "str", ("draft", "checked")),
    Field("question", "str"),
    Field("answer", "str"),
    Field("evidence", "list"),
)
SUMMARY_FIELDS = (*QUESTION_FIELDS, Field("critical", "bool"))  # critical: summaries only
EVIDENCE_FIELDS = (Field("id", "str"), Field("paper", "str"), Field("page", "int"))
QUOTE_FIELDS = (Field("id", "str"), Field("quote", "str"))


@dataclass(frozen=True)
class Paper:
    key: str
    sha256: str
    title: str


@dataclass(frozen=True)
class Evidence:
    id: str
    paper: str
    page: int


@dataclass(frozen=True)
class Question:
    where: str
    id: str
    split: str
    type: str
    focus: str
    critical: bool
    status: str
    question: str
    answer: str
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True)
class GoldSet:
    papers: dict[str, Paper]
    questions: tuple[Question, ...]

    def evidence(self) -> list[Evidence]:
        return [item for question in self.questions for item in question.evidence]


def load(gold_dir: Path, problems: Problems) -> GoldSet:
    """Read the committed files, reporting every problem the committed checks find."""
    papers = _load_papers(gold_dir / "papers.jsonl", problems)
    questions: list[Question] = []
    seen_questions: set[str] = set()
    seen_evidence: set[str] = set()
    for where, record in read_jsonl(gold_dir / "questions.jsonl", problems):
        question = _question(where, record, problems)
        if question is None:
            continue
        if question.id in seen_questions:
            problems.add(where, f"duplicate question id {question.id!r}")
            continue
        seen_questions.add(question.id)
        for item in question.evidence:
            if item.id in seen_evidence:
                problems.add(where, f"duplicate evidence id {item.id!r}")
            seen_evidence.add(item.id)
            if item.paper not in papers:
                problems.add(
                    where,
                    f"evidence {item.id} names paper {item.paper!r}, which isn't in papers.jsonl",
                )
        _check_type_rule(question, problems)
        questions.append(question)
    return GoldSet(papers, tuple(questions))


def _load_papers(path: Path, problems: Problems) -> dict[str, Paper]:
    papers: dict[str, Paper] = {}
    hashes: set[str] = set()
    for where, record in read_jsonl(path, problems):
        if _has_quote(where, record, problems) or not check(
            record, PAPER_FIELDS, where, problems, ignored=QUOTE
        ):
            continue
        paper = Paper(text(record, "paper"), text(record, "sha256"), text(record, "title"))
        if not _SHA256.fullmatch(paper.sha256):
            problems.add(where, "sha256 must be 64 lower-case hex digits")
        elif paper.key in papers:
            problems.add(where, f"duplicate paper {paper.key!r}")
        elif paper.sha256 in hashes:
            problems.add(where, f"paper {paper.key!r} has the same sha256 as another paper")
        else:
            papers[paper.key] = paper
            hashes.add(paper.sha256)
    return papers


def _has_quote(where: str, record: JsonObject, problems: Problems) -> bool:
    """Report a quote in a committed line, at the line or in its evidence (Invariant 5)."""
    if "quote" in record or any("quote" in item for item in objects(record.get("evidence"))):
        problems.add(where, f"has a 'quote' field; quotes stay in {QUOTES_FILE}")
        return True
    return False


def _question(where: str, record: JsonObject, problems: Problems) -> Question | None:
    valid = not _has_quote(where, record, problems)
    fields = SUMMARY_FIELDS if record.get("focus") == "summary" else QUESTION_FIELDS
    valid = check(record, fields, where, problems, ignored=QUOTE) and valid
    evidence: list[Evidence] = []
    raw = record.get("evidence")
    for number, item in enumerate(raw if isinstance(raw, list) else [], 1):
        if not isinstance(item, dict):
            problems.add(where, f"evidence {number} must be an object")
            valid = False
            continue
        if check(item, EVIDENCE_FIELDS, f"{where}: evidence {number}", problems, ignored=QUOTE):
            evidence.append(Evidence(text(item, "id"), text(item, "paper"), integer(item, "page")))
            if integer(item, "page") < 1:
                problems.add(where, f"evidence {number}: page must be 1 or more")
        else:
            valid = False
    if not valid:
        return None
    return Question(
        where,
        text(record, "id"),
        text(record, "split"),
        text(record, "type"),
        text(record, "focus"),
        record.get("critical") is True,
        text(record, "status"),
        text(record, "question"),
        text(record, "answer"),
        tuple(evidence),
    )


def _check_type_rule(question: Question, problems: Problems) -> None:
    if question.focus == "summary" and question.type not in SUMMARY_TYPES:
        problems.add(question.where, f"a summary question can't be {question.type}")
        return
    papers = len({item.paper for item in question.evidence})
    items = len(question.evidence)
    match question.type:
        case "single" if papers != 1:
            message = f"a single question needs evidence from exactly one paper, not {papers}"
        case "multi" if papers < 2:
            message = f"a multi question needs evidence from at least two papers, not {papers}"
        case "multihop" if items < 2:
            message = f"a multihop question needs at least two evidence items, not {items}"
        case "unanswerable" if items:
            message = f"an unanswerable question has no evidence, not {items} item"
            message += "s" if items > 1 else ""
        case _:
            return
    problems.add(question.where, message)


@dataclass(frozen=True)
class Quote:
    where: str
    text: str


def load_quotes(gold_dir: Path, problems: Problems) -> dict[str, Quote] | None:
    """The local quotes by evidence ID, or None when the local file isn't there."""
    path = gold_dir / QUOTES_FILE
    if not path.exists():
        return None
    quotes: dict[str, Quote] = {}
    for where, record in read_jsonl(path, problems):
        if not check(record, QUOTE_FIELDS, where, problems):
            continue
        evidence_id = text(record, "id")
        if evidence_id in quotes:
            problems.add(where, f"a second quote for {evidence_id!r}")
            continue
        quotes[evidence_id] = Quote(where, text(record, "quote"))
    return quotes


def check_quotes(
    gold: GoldSet,
    quotes: dict[str, Quote],
    library: Path | None,
    problems: Problems,
) -> int:
    """Check the local quotes against the evidence and the PDFs; return how many were found."""
    evidence = gold.evidence()
    known = {item.id for item in evidence}
    for item in evidence:
        if item.id not in quotes:
            problems.add("", f"evidence {item.id} has no quote in {QUOTES_FILE}")
    for evidence_id, quote in quotes.items():
        if evidence_id not in known:
            problems.add(quote.where, f"quote for unknown evidence {evidence_id!r}")
    _check_overlap(gold, quotes, problems)
    return _check_pages(gold, quotes, library, problems)


def _check_overlap(gold: GoldSet, quotes: dict[str, Quote], problems: Problems) -> None:
    quote_words = {evidence_id: words(quote.text) for evidence_id, quote in sorted(quotes.items())}
    for question in gold.questions:
        for name, written in (("question", question.question), ("answer", question.answer)):
            own = words(written)
            for evidence_id, quoted in quote_words.items():
                shared = longest_common_run(own, quoted)
                if shared >= OVERLAP_LIMIT:
                    problems.add(
                        question.where,
                        f"{name} shares {shared} consecutive words with {evidence_id}'s quote",
                    )


def _check_pages(
    gold: GoldSet, quotes: dict[str, Quote], library: Path | None, problems: Problems
) -> int:
    if library is None:
        problems.add("", "PAPYR_LIBRARY_DIR isn't set, so the quotes can't be checked")
        return 0
    found = pdf.pdfs_by_sha256(library) if library.is_dir() else {}
    pages: dict[str, list[str]] = {}
    for key, paper in gold.papers.items():
        if paper.sha256 in found:
            pages[key] = pdf.page_texts(found[paper.sha256])
        else:
            problems.add("", f"no PDF in the library matches {key} ({paper.title})")
    checked = 0
    for item in gold.evidence():
        if item.id not in quotes or item.paper not in pages:
            continue
        texts = pages[item.paper]
        if item.page > len(texts):
            problems.add(
                "",
                f"evidence {item.id}: page {item.page} is past the end of {item.paper} "
                f"({len(texts)} pages)",
            )
        elif contains(words(texts[item.page - 1]), words(quotes[item.id].text)):
            checked += 1
        else:
            problems.add(
                "", f"evidence {item.id}: quote not found on page {item.page} of {item.paper}"
            )
    return checked


def mix(gold: GoldSet) -> list[str]:
    """The summary lines: question count, drafts, and the mix by split, focus and type."""
    drafts = sum(question.status == "draft" for question in gold.questions)
    counts = Counter((q.split, q.focus, q.type) for q in gold.questions)
    critical = Counter(q.split for q in gold.questions if q.critical)
    lines = [f"questions: {len(gold.questions)}, still draft: {drafts}"]
    for split in SPLITS:
        facts = ", ".join(f"{kind} {counts[split, 'fact', kind]}" for kind in TYPES)
        summaries = ", ".join(f"{kind} {counts[split, 'summary', kind]}" for kind in SUMMARY_TYPES)
        lines.append(f"{split} fact: {facts}")
        lines.append(f"{split} summary: {summaries}, critical {critical[split]}")
    return lines
