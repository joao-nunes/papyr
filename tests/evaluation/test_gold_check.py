"""`make gold-check`: spec 002, AC1 (committed files) and AC2 (quotes against the PDFs)."""

from pathlib import Path

import pytest

from goldtools import (
    SENTENCE,
    SENTENCE_AS_SET,
    errors,
    paper,
    question,
    run_cli,
    write_gold,
    write_pdf,
)

ROOT = Path(__file__).resolve().parents[2]

PAPERS = [paper("p01"), paper("p02")]
VALID = [
    question("q001"),
    question("q002", "multi", evidence=[("p01", 1), ("p02", 3)]),
    question("q003", "multihop", "heldout", evidence=[("p01", 1), ("p01", 2)]),
    question("q004", "unanswerable", "unassigned", evidence=[], status="draft"),
    question("q005", focus="summary", critical=True),
    question("q006", "multi", "heldout", [("p01", 1), ("p02", 2)], focus="summary", critical=False),
    question(
        "q007", "multihop", "unassigned", [("p01", 1), ("p01", 2)], focus="summary", critical=True
    ),
]


def test_a_valid_gold_set_passes_and_prints_its_mix(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gold = write_gold(tmp_path, PAPERS, VALID)
    code, out = run_cli(capsys, ["gold-check", "--gold", str(gold)])
    assert (code, out) == (
        0,
        [
            "questions: 7, still draft: 1",
            "dev fact: single 1, multi 1, multihop 0, unanswerable 0",
            "dev summary: single 1, multi 0, multihop 0, critical 1",
            "heldout fact: single 0, multi 0, multihop 1, unanswerable 0",
            "heldout summary: single 0, multi 1, multihop 0, critical 0",
            "unassigned fact: single 0, multi 0, multihop 0, unanswerable 1",
            "unassigned summary: single 0, multi 0, multihop 1, critical 1",
            "quotes checked: not run (no evidence.local.jsonl)",
        ],
    )


QUOTED_EVIDENCE = {"id": "q001-e1", "paper": "p01", "page": 1, "quote": "x"}


def _without(line: dict[str, object], field: str) -> dict[str, object]:
    return {key: value for key, value in line.items() if key != field}


@pytest.mark.parametrize(
    ("bad", "expected"),
    [
        pytest.param(
            [question("q001"), question("q001")],
            "questions.jsonl:2: duplicate question id 'q001'",
            id="duplicate id",
        ),
        pytest.param(
            [_without(question("q001"), "split")],
            "questions.jsonl:1: missing field 'split'",
            id="missing split",
        ),
        pytest.param(
            [question("q001", "yesno")],
            "questions.jsonl:1: type must be one of single, multi, multihop, unanswerable, "
            "not 'yesno'",
            id="unknown type",
        ),
        pytest.param(
            [_without(question("q001"), "focus")],
            "questions.jsonl:1: missing field 'focus'",
            id="missing focus",
        ),
        pytest.param(
            [question("q001", focus="overview")],
            "questions.jsonl:1: focus must be one of fact, summary, not 'overview'",
            id="unknown focus",
        ),
        pytest.param(
            [question("q001", "unanswerable", evidence=[], focus="summary", critical=False)],
            "questions.jsonl:1: a summary question can't be unanswerable",
            id="unanswerable summary",
        ),
        pytest.param(
            [question("q001", focus="summary")],
            "questions.jsonl:1: missing field 'critical'",
            id="summary without critical",
        ),
        pytest.param(
            [question("q001", focus="summary", critical="yes")],
            "questions.jsonl:1: critical must be true or false, not 'yes'",
            id="critical not a boolean",
        ),
        pytest.param(
            [question("q001", critical=True)],
            "questions.jsonl:1: unknown field 'critical'",
            id="critical on a fact question",
        ),
        pytest.param(
            [question("q001", notes="todo")],
            "questions.jsonl:1: unknown field 'notes'",
            id="extra field",
        ),
        pytest.param(
            [question("q001", evidence=[("p99", 1)])],
            "questions.jsonl:1: evidence q001-e1 names paper 'p99', which isn't in papers.jsonl",
            id="unknown paper",
        ),
        pytest.param(
            [question("q001", evidence=[("p01", 1), ("p02", 1)])],
            "questions.jsonl:1: a single question needs evidence from exactly one paper, not 2",
            id="single with two papers",
        ),
        pytest.param(
            [question("q001", "multi", evidence=[("p01", 1), ("p01", 2)])],
            "questions.jsonl:1: a multi question needs evidence from at least two papers, not 1",
            id="multi with one paper",
        ),
        pytest.param(
            [question("q001", "multihop")],
            "questions.jsonl:1: a multihop question needs at least two evidence items, not 1",
            id="multihop with one item",
        ),
        pytest.param(
            [question("q001", "unanswerable")],
            "questions.jsonl:1: an unanswerable question has no evidence, not 1 item",
            id="unanswerable with evidence",
        ),
        pytest.param(
            [question("q001", evidence=[]) | {"evidence": [QUOTED_EVIDENCE]}],
            "questions.jsonl:1: has a 'quote' field; quotes stay in evidence.local.jsonl",
            id="quote in a committed file",
        ),
    ],
)
def test_a_broken_gold_set_fails_naming_the_line(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    bad: list[dict[str, object]],
    expected: str,
) -> None:
    gold = write_gold(tmp_path, PAPERS, bad)
    code, out = run_cli(capsys, ["gold-check", "--gold", str(gold)])
    assert code == 1
    assert errors(out) == [f"error: {expected}"]


@pytest.mark.parametrize(
    ("papers", "questions", "expected"),
    [
        pytest.param(
            PAPERS, [question("q001", quote="x")], "questions.jsonl:1", id="on a question line"
        ),
        pytest.param(
            [paper("p01") | {"quote": "x"}, paper("p02")],
            VALID,
            "papers.jsonl:1",
            id="on a paper line",
        ),
    ],
)
def test_a_quote_anywhere_in_a_committed_file_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    papers: list[dict[str, object]],
    questions: list[dict[str, object]],
    expected: str,
) -> None:
    # Invariant 5: paper text never reaches a committed file.
    gold = write_gold(tmp_path, papers, questions)
    code, out = run_cli(capsys, ["gold-check", "--gold", str(gold)])
    assert code == 1
    assert f"error: {expected}: has a 'quote' field; quotes stay in evidence.local.jsonl" in out


def test_the_committed_gold_set_is_valid(capsys: pytest.CaptureFixture[str]) -> None:
    # The part CI can check: no PDFs or quotes there (spec 002, Validator).
    code, out = run_cli(capsys, ["gold-check", "--gold", str(ROOT / "evals/gold"), "--committed"])
    assert errors(out) == []
    assert code == 0


# --- AC2: quotes against the PDFs ---------------------------------------------------------


@pytest.fixture
def library(tmp_path: Path) -> tuple[Path, str]:
    folder = tmp_path / "library"
    sha = write_pdf(folder / "paper.pdf", ["A first page about something else.", SENTENCE_AS_SET])
    return folder, sha


def check_quote(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    library: tuple[Path, str],
    quotes: dict[str, str],
    *,
    page: int = 2,
    environ: dict[str, str] | None = None,
    fields: dict[str, object] | None = None,
) -> tuple[int, list[str]]:
    folder, sha = library
    gold = write_gold(
        tmp_path,
        [paper("p01", sha)],
        [question("q001", evidence=[("p01", page)]) | (fields or {})],
        quotes,
    )
    env = {"PAPYR_LIBRARY_DIR": str(folder)} if environ is None else environ
    return run_cli(capsys, ["gold-check", "--gold", str(gold)], env)


@pytest.mark.parametrize(
    "quote",
    [
        pytest.param("Electroluminescence imaging reveals micro-cracks", id="as printed"),
        pytest.param("electroluminescence imaging reveals microcracks", id="unhyphenated"),
    ],
)
def test_a_quote_split_across_lines_is_found_on_its_page(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    library: tuple[Path, str],
    quote: str,
) -> None:
    code, out = check_quote(tmp_path, capsys, library, {"q001-e1": quote})
    assert errors(out) == []
    assert out[-1] == "quotes checked: 1/1"
    assert code == 0


@pytest.mark.parametrize(
    ("quote", "page"),
    [
        pytest.param("Electroluminescence imaging reveals micro-cracks", 1, id="wrong page"),
        pytest.param("imaging reveals micro", 2, id="cut mid-word"),
    ],
)
def test_a_quote_not_on_its_page_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    library: tuple[Path, str],
    quote: str,
    page: int,
) -> None:
    code, out = check_quote(tmp_path, capsys, library, {"q001-e1": quote}, page=page)
    assert code == 1
    assert errors(out) == [f"error: evidence q001-e1: quote not found on page {page} of p01"]
    assert out[-1] == "quotes checked: 0/1"


def test_evidence_and_quotes_must_pair_up(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], library: tuple[Path, str]
) -> None:
    code, out = check_quote(tmp_path, capsys, library, {"q009-e1": "imaging reveals"})
    assert code == 1
    assert errors(out) == [
        "error: evidence q001-e1 has no quote in evidence.local.jsonl",
        "error: evidence.local.jsonl:1: quote for unknown evidence 'q009-e1'",
    ]


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param(
            {}, "error: PAPYR_LIBRARY_DIR isn't set, so the quotes can't be checked", id="unset"
        ),
        pytest.param(
            None, "error: no PDF in the library matches p01 (Title of p01)", id="PDF missing"
        ),
    ],
)
def test_quotes_without_their_pdfs_fail(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    environ: dict[str, str] | None,
    expected: str,
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    env = {"PAPYR_LIBRARY_DIR": str(empty)} if environ is None else environ
    code, out = check_quote(
        tmp_path, capsys, (empty, "f" * 64), {"q001-e1": "imaging"}, environ=env
    )
    assert code == 1
    assert errors(out) == [expected]
    assert out[-1] == "quotes checked: 0/1"


FIRST_12 = (
    "Electroluminescence imaging reveals micro-cracks in monocrystalline cells, which reduce "
    "the power output"
)
FIRST_11 = (
    "Electroluminescence imaging reveals micro-cracks in monocrystalline cells, which reduce "
    "the power"
)


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        pytest.param(
            {"answer": f"{FIRST_12}, as reported."},
            ["error: questions.jsonl:1: answer shares 12 consecutive words with q001-e1's quote"],
            id="answer with 12 words",
        ),
        pytest.param({"answer": f"{FIRST_11} of modules."}, [], id="answer with 11 words"),
        pytest.param(
            {"question": f"Is it true that {FIRST_12}?"},
            ["error: questions.jsonl:1: question shares 12 consecutive words with q001-e1's quote"],
            id="question with 12 words",
        ),
    ],
)
def test_questions_and_answers_must_not_copy_a_quote(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    library: tuple[Path, str],
    fields: dict[str, object],
    expected: list[str],
) -> None:
    code, out = check_quote(tmp_path, capsys, library, {"q001-e1": SENTENCE}, fields=fields)
    assert errors(out) == expected
    assert code == (1 if expected else 0)
