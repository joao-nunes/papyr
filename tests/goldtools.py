"""Builders for evaluation tests: small gold sets, runs and PDFs written to a temporary folder."""

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

import pymupdf
import pytest

from papyr.evaluation.cli import main
from papyr.evaluation.runs import fingerprint

NOW = datetime(2026, 12, 11, 9, 30, tzinfo=UTC)

# The AC2 sentence (18 words), set with line breaks after "Electro-" and "micro-" as a
# two-column paper would hyphenate it. Invented: no paper text is committed (Invariant 5).
SENTENCE = (
    "Electroluminescence imaging reveals micro-cracks in monocrystalline cells, which reduce "
    "the power output of affected photovoltaic modules over time."
)
SENTENCE_AS_SET = (
    "Electro-\nluminescence imaging reveals micro-\ncracks in monocrystalline cells, which\n"
    "reduce the power output of affected\nphotovoltaic modules over time."
)


def paper(key: str, sha256: str | None = None) -> dict[str, object]:
    return {
        "paper": key,
        "sha256": sha256 or hashlib.sha256(key.encode()).hexdigest(),
        "doi": None,
        "title": f"Title of {key}",
        "year": 2024,
    }


def question(
    qid: str,
    kind: str = "single",
    split: str = "dev",
    evidence: Sequence[tuple[str, int]] = (("p01", 1),),
    **fields: object,
) -> dict[str, object]:
    line: dict[str, object] = {
        "id": qid,
        "split": split,
        "type": kind,
        "focus": "fact",
        "status": "checked",
        "question": f"What does {qid} ask?",
        "answer": f"The answer to {qid}.",
        "evidence": [
            {"id": f"{qid}-e{n}", "paper": key, "page": page}
            for n, (key, page) in enumerate(evidence, 1)
        ],
    }
    line.update(fields)
    return line


def write_jsonl(path: Path, lines: Iterable[Mapping[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))


def write_gold(
    root: Path,
    papers: Sequence[Mapping[str, object]],
    questions: Sequence[Mapping[str, object]],
    quotes: Mapping[str, str] | None = None,
) -> Path:
    gold = root / "gold"
    write_jsonl(gold / "papers.jsonl", papers)
    write_jsonl(gold / "questions.jsonl", questions)
    if quotes is not None:
        write_jsonl(
            gold / "evidence.local.jsonl",
            [{"id": eid, "quote": quote} for eid, quote in quotes.items()],
        )
    return gold


def write_pdf(path: Path, pages: Sequence[str]) -> str:
    """Write a PDF with one text block per page and return its SHA-256."""
    document = pymupdf.open()
    for text in pages:
        document.new_page().insert_text((72, 72), text)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))
    document.close()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def answer_line(qid: str, **fields: object) -> dict[str, object]:
    line: dict[str, object] = {
        "id": qid,
        "retrieved": [],
        "answer": f"Answer to {qid}.",
        "abstained": False,
        "citations": [],
        "cost_usd": 0.0,
        "billed_usd": 0.0,
        "latency_s": 1.0,
    }
    line.update(fields)
    return line


def write_run(
    root: Path,
    answers: Sequence[Mapping[str, object]],
    *,
    split: str = "dev",
    api_mode: str = "batch",
    config: Mapping[str, object] | None = None,
    run_id: str = "r1",
    grades: Mapping[str, Sequence[Mapping[str, object]]] | None = None,
) -> Path:
    run = root / "runs" / run_id
    configuration = dict(config or {"model": "claude-haiku-5-5"})
    manifest = {
        "run_id": run_id,
        "split": split,
        "created": "2026-12-11T09:00:00+00:00",
        "commit": "0" * 40,
        "api_mode": api_mode,
        "config": configuration,
        "fingerprint": fingerprint(configuration),
    }
    run.mkdir(parents=True, exist_ok=True)
    (run / "manifest.json").write_text(json.dumps(manifest))
    write_jsonl(run / "answers.jsonl", answers)
    for grader, lines in (grades or {}).items():
        write_jsonl(run / "grades" / f"{grader}.jsonl", lines)
    return run


def run_cli(
    capsys: pytest.CaptureFixture[str],
    argv: Sequence[str],
    environ: Mapping[str, str] | None = None,
) -> tuple[int, list[str]]:
    code = main(list(argv), now=lambda: NOW, environ=environ or {})
    return code, capsys.readouterr().out.splitlines()


def errors(lines: Sequence[str]) -> list[str]:
    return [line for line in lines if line.startswith(("error: ", "refused: "))]
