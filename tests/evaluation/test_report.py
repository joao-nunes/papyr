"""`make eval-report`: spec 002, AC3 (recall), AC4 (answer metrics) and AC5 (guards)."""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from goldtools import (
    answer_line,
    errors,
    paper,
    question,
    run_cli,
    write_gold,
    write_jsonl,
    write_run,
)

P1, P2 = paper("p01"), paper("p02")
SHA1, SHA2 = str(P1["sha256"]), str(P2["sha256"])

QUOTE_1 = "cracks spread along the busbar under thermal cycling stress in the field"
QUOTE_2 = "one two three four five six seven eight nine ten"


def report(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    run: Path,
    *extra: str,
) -> tuple[int, list[str], dict[str, object]]:
    code, out = run_cli(capsys, ["eval-report", str(run), "--gold", str(tmp_path / "gold"), *extra])
    path = run / "report.json"
    data: dict[str, object] = json.loads(path.read_text()) if path.exists() else {}
    return code, out, data


def row(data: Mapping[str, object], name: str) -> dict[str, object]:
    rows = data["rows"]
    assert isinstance(rows, dict)
    found = rows[name]
    assert isinstance(found, dict)
    return found


def metric(data: Mapping[str, object], name: str, key: str) -> object:
    value = row(data, name)[key]
    if isinstance(value, dict) and "value" in value:
        return value["value"]
    return value


def passage(rank: int, sha: str, text: str) -> dict[str, object]:
    return {"rank": rank, "paper": sha, "page_start": 1, "page_end": 1, "text": text}


def filler(ranks: Sequence[int], sha: str = SHA2) -> list[dict[str, object]]:
    return [passage(rank, sha, f"unrelated filler passage number {rank}") for rank in ranks]


# --- AC3: retrieval recall -----------------------------------------------------------------


def recall_run(
    tmp_path: Path, retrieved: list[dict[str, object]], *more: dict[str, object]
) -> Path:
    write_gold(
        tmp_path,
        [P1, P2],
        [question("q001", "multi", evidence=[("p01", 1), ("p02", 1)])]
        + [question(str(line["id"]), evidence=[("p01", 2)]) for line in more],
        {"q001-e1": QUOTE_1, "q001-e2": QUOTE_2}
        | {f"{line['id']}-e1": "busbar cracks" for line in more},
    )
    retrieval_only: dict[str, object] = {"answer": None, "citations": []}
    return write_run(
        tmp_path,
        [
            answer_line("q001", retrieved=retrieved) | retrieval_only,
            *(line | retrieval_only for line in more),
        ],
    )


def second_quote_at(rank: int, matched: int) -> list[dict[str, object]]:
    words = QUOTE_2.split()
    partial = " ".join([*words[:matched], "different", *words[matched + 1 :]])
    ranks = [r for r in range(1, 21) if r not in (3, rank)]
    return [passage(3, SHA1, f"As shown, {QUOTE_1}."), passage(rank, SHA2, partial), *filler(ranks)]


@pytest.mark.parametrize(
    ("retrieved", "expected"),
    [
        pytest.param(second_quote_at(12, 7), (0.5, 0.5, 0.5), id="7 of 10 at rank 12"),
        pytest.param(second_quote_at(12, 8), (0.5, 0.5, 1.0), id="8 of 10 at rank 12"),
        pytest.param(second_quote_at(10, 8), (0.5, 1.0, 1.0), id="8 of 10 at rank 10"),
        pytest.param(
            [passage(1, SHA1, QUOTE_1), passage(2, SHA1, QUOTE_2), *filler(range(3, 21))],
            (0.5, 0.5, 0.5),
            id="second quote from the wrong paper",
        ),
        pytest.param(
            [
                passage(1, SHA1, QUOTE_1),
                passage(2, SHA2, "one two three four five"),
                passage(3, SHA2, "six seven eight nine ten"),
                *filler(range(4, 21)),
            ],
            (0.5, 0.5, 0.5),
            id="second quote in two halves",
        ),
    ],
)
def test_recall_counts_an_item_when_one_passage_of_its_paper_holds_80_percent(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    retrieved: list[dict[str, object]],
    expected: tuple[float, float, float],
) -> None:
    code, _, data = report(tmp_path, capsys, recall_run(tmp_path, retrieved))
    assert code == 0
    got = tuple(metric(data, "multi", f"recall@{k}") for k in (5, 10, 20))
    assert got == expected


def test_recall_is_pooled_over_evidence_items(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    single = answer_line("q002", retrieved=[passage(1, SHA1, "Busbar cracks were common.")])
    run = recall_run(tmp_path, filler(range(1, 21)), single)
    code, _, data = report(tmp_path, capsys, run)
    assert code == 0
    assert row(data, "overall")["recall@10"] == {
        "value": pytest.approx(1 / 3),
        "numerator": 1,
        "denominator": 3,
    }


def test_a_short_quote_needs_80_percent_rounded_up(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_gold(tmp_path, [P1], [question("q001")], {"q001-e1": "busbar micro cracks"})
    retrieved = [passage(1, SHA1, "Busbar micro defects were common.")]  # 2 of 3 words
    run = write_run(tmp_path, [answer_line("q001", retrieved=retrieved, answer=None)])
    code, _, data = report(tmp_path, capsys, run)
    assert (code, metric(data, "single", "recall@5")) == (0, 0.0)


# --- AC4: answer metrics -------------------------------------------------------------------


def cite(index: int) -> dict[str, object]:
    return {"index": index, "paper": SHA1, "page": 1, "passage": "...", "claim": "..."}


def grade(qid: str, correctness: str, supports: Sequence[bool] = ()) -> dict[str, object]:
    return {
        "id": qid,
        "correctness": correctness,
        "citations": [{"index": i, "supports": s} for i, s in enumerate(supports)],
    }


GRADED_QUESTIONS = [
    question("s1"),
    question("s2"),
    question("m1", "multi", evidence=[("p01", 1), ("p02", 1)]),
    question("m2", "multi", evidence=[("p01", 1), ("p02", 1)]),
    question("u1", "unanswerable", evidence=[]),
    question("u2", "unanswerable", evidence=[]),
    question("h1", "multihop", evidence=[("p01", 1), ("p01", 2)]),
]
GRADED_ANSWERS = [
    answer_line("s1", citations=[cite(0)]),
    answer_line("s2", citations=[cite(0)]),
    answer_line("m1", citations=[cite(0)]),
    answer_line("m2", answer=None, abstained=True),
    answer_line("u1", answer=None, abstained=True),
    answer_line("u2"),
    answer_line("h1"),
]
OWNER_GRADES = [
    grade("s1", "correct", [True]),
    grade("s2", "partial", [True]),
    grade("m1", "incorrect", [False]),
    grade("u2", "incorrect"),
    grade("h1", "correct"),
]


def test_answer_metrics_exclude_multihop_from_the_overall_row(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_gold(tmp_path, [P1, P2], GRADED_QUESTIONS)
    run = write_run(tmp_path, GRADED_ANSWERS, grades={"owner": OWNER_GRADES})
    code, _, data = report(tmp_path, capsys, run)
    assert code == 0
    overall = row(data, "overall")
    assert overall["correctness"] == {"value": 0.375, "numerator": 1.5, "denominator": 4}
    assert overall["false_abstention"] == {"value": 0.25, "numerator": 1, "denominator": 4}
    assert overall["abstention"] == {"value": 0.5, "numerator": 1, "denominator": 2}
    assert overall["citation_precision"] == {
        "value": pytest.approx(2 / 3),
        "numerator": 2,
        "denominator": 3,
    }
    assert metric(data, "multihop", "correctness") == 1.0
    assert data["grader"] == "owner"
    assert not (tmp_path / "gold" / "heldout_log.jsonl").exists()  # a dev run isn't logged


def ratio_of(numerator: float, denominator: int) -> dict[str, object]:
    return {
        "value": pytest.approx(numerator / denominator),
        "numerator": numerator,
        "denominator": denominator,
    }


def summary(qid: str, kind: str = "single", critical: bool = True) -> dict[str, object]:
    evidence = {"multi": [("p01", 1), ("p02", 1)], "multihop": [("p01", 1), ("p01", 2)]}
    return question(
        qid, kind, evidence=evidence.get(kind, [("p01", 1)]), focus="summary", critical=critical
    )


def test_summaries_have_their_own_rows_and_stay_out_of_the_factual_ones(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_gold(
        tmp_path,
        [P1, P2],
        [
            question("f1"),
            question("f2"),
            summary("s1"),
            summary("s2", critical=False),
            summary("sm", "multi"),
            summary("sh", "multihop"),
        ],
    )
    answers = [
        answer_line("f1", citations=[cite(0)], cost_usd=0.01),
        answer_line("f2", citations=[cite(0)], cost_usd=0.01),
        answer_line("s1", citations=[cite(0)], cost_usd=0.03),
        answer_line("s2", citations=[cite(0)], cost_usd=0.03),
        answer_line("sm", cost_usd=0.03),
        answer_line("sh", cost_usd=0.03),
    ]
    grades = [
        grade("f1", "correct", [True]),
        grade("f2", "incorrect", [False]),
        grade("s1", "correct", [True]),
        grade("s2", "correct", [True]),
        grade("sm", "partial"),
        grade("sh", "incorrect"),
    ]
    run = write_run(tmp_path, answers, grades={"owner": grades})
    code, _, data = report(tmp_path, capsys, run)
    assert code == 0
    for name in ("single", "overall"):
        assert row(data, name)["correctness"] == ratio_of(1, 2)
        assert row(data, name)["citation_precision"] == ratio_of(1, 2)
    assert row(data, "multi") == {"citation_precision": "none"}
    assert row(data, "multihop") == {"citation_precision": "none"}
    assert row(data, "summary single")["correctness"] == ratio_of(2, 2)
    assert row(data, "summary multi")["correctness"] == ratio_of(0.5, 1)
    assert row(data, "summary multihop")["correctness"] == ratio_of(0, 1)
    assert row(data, "summary")["correctness"] == ratio_of(2.5, 3)
    assert row(data, "summary critical")["correctness"] == ratio_of(1.5, 2)
    assert row(data, "all answers") == {"citation_precision": ratio_of(3, 4)}
    cost = data["cost"]
    assert isinstance(cost, dict)
    assert cost["per_answer_usd"] == pytest.approx(0.14 / 6)


def test_summaries_stay_out_of_the_factual_recall_and_abstention(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_gold(
        tmp_path,
        [P1, P2],
        [question("f1"), summary("s1", critical=False)],
        {"f1-e1": QUOTE_1, "s1-e1": QUOTE_2},
    )
    answers = [
        answer_line("f1", retrieved=[passage(1, SHA1, QUOTE_1)]),
        answer_line("s1", retrieved=filler(range(1, 11)), answer=None, abstained=True),
    ]
    code, _, data = report(tmp_path, capsys, write_run(tmp_path, answers))
    assert code == 0
    assert row(data, "single")["recall@10"] == ratio_of(1, 1)
    assert row(data, "overall")["false_abstention"] == ratio_of(0, 1)
    assert row(data, "summary single")["recall@10"] == ratio_of(0, 1)
    assert row(data, "summary single")["false_abstention"] == ratio_of(1, 1)


@pytest.mark.parametrize(
    ("api_mode", "expected"),
    [("standard", {"value": 19.0, "count": 20}), ("batch", "not measured")],
)
def test_latency_is_the_nearest_rank_p95_of_standard_runs_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], api_mode: str, expected: object
) -> None:
    ids = [f"q{n:03}" for n in range(1, 21)]
    write_gold(tmp_path, [P1], [question(qid) for qid in ids])
    answers = [answer_line(qid, answer=None, latency_s=float(n)) for n, qid in enumerate(ids, 1)]
    code, _, data = report(tmp_path, capsys, write_run(tmp_path, answers, api_mode=api_mode))
    assert code == 0
    assert data["latency_p95_s"] == expected


def test_cost_per_answer_uses_standard_prices_and_the_total_is_billed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_gold(tmp_path, [P1], [question("q1"), question("q2"), question("q3")])
    answers = [
        answer_line(qid, answer=None, cost_usd=cost, billed_usd=cost / 2)
        for qid, cost in (("q1", 0.01), ("q2", 0.02), ("q3", 0.03))
    ]
    code, _, data = report(tmp_path, capsys, write_run(tmp_path, answers))
    assert code == 0
    assert data["cost"] == {
        "per_answer_usd": pytest.approx(0.02),
        "total_billed_usd": pytest.approx(0.03),
        "count": 3,
    }


# --- AC5: the harness guards its inputs ----------------------------------------------------

SPLIT_GOLD = [
    question("q001"),
    question("q002", split="heldout"),
    question("q003", split="heldout"),
]


@pytest.mark.parametrize(
    ("split", "ids", "expected"),
    [
        pytest.param("dev", ["q001", "q999"], "refused: q999 isn't in the gold set", id="unknown"),
        pytest.param(
            "dev",
            ["q001", "q002"],
            "refused: the run is 'dev' but q002 is in 'heldout'",
            id="held-out question in a dev run",
        ),
        pytest.param(
            "heldout", ["q002"], "refused: the 'heldout' run is missing q003", id="subset"
        ),
        pytest.param(
            "dev",
            ["q001", "q001"],
            "refused: q001 appears twice in answers.jsonl",
            id="duplicate",
        ),
    ],
)
def test_a_run_must_be_exactly_its_split(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    split: str,
    ids: list[str],
    expected: str,
) -> None:
    write_gold(tmp_path, [P1], SPLIT_GOLD)
    run = write_run(tmp_path, [answer_line(qid, answer=None) for qid in ids], split=split)
    code, out, data = report(tmp_path, capsys, run)
    assert (code, errors(out), data) == (1, [expected], {})
    assert not (tmp_path / "gold" / "heldout_log.jsonl").exists()


def heldout_run(tmp_path: Path, run_id: str, model: str, api_mode: str = "batch") -> Path:
    answers = [answer_line(qid, answer=None) for qid in ("q002", "q003")]
    return write_run(
        tmp_path,
        answers,
        split="heldout",
        run_id=run_id,
        api_mode=api_mode,
        config={"model": model},
    )


SPLIT_QUOTES = {"q001-e1": "busbar cracks", "q002-e1": "busbar cracks", "q003-e1": "busbar cracks"}


def test_each_configuration_sees_the_heldout_split_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_gold(tmp_path, [P1], SPLIT_GOLD, SPLIT_QUOTES)
    log = tmp_path / "gold" / "heldout_log.jsonl"

    first = heldout_run(tmp_path, "r1", "claude-haiku-5-5", api_mode="standard")
    assert report(tmp_path, capsys, first)[0] == 0
    entry = json.loads(log.read_text())
    assert entry == {
        "fingerprint": json.loads((first / "manifest.json").read_text())["fingerprint"],
        "run": "r1",
        "date": "2026-12-11",
    }

    again = heldout_run(tmp_path, "r2", "claude-haiku-5-5")  # batch mode, same configuration
    code, out, data = report(tmp_path, capsys, again)
    assert (code, errors(out), data) == (
        1,
        [
            f"refused: configuration {entry['fingerprint']} already had its held-out report "
            "(run r1, 2026-12-11)"
        ],
        {},
    )

    changed = heldout_run(tmp_path, "r3", "claude-sonnet-5-5")
    assert report(tmp_path, capsys, changed)[0] == 0
    assert [json.loads(line)["run"] for line in log.read_text().splitlines()] == ["r1", "r3"]


@pytest.mark.parametrize(
    ("quotes", "answer", "expected"),
    [
        pytest.param(
            None,
            None,
            "recall is not computed (the local evidence.local.jsonl is needed)",
            id="no local quotes",
        ),
        pytest.param(SPLIT_QUOTES, "An answer.", "the answers are not graded yet", id="ungraded"),
    ],
)
def test_an_incomplete_heldout_report_is_refused_and_not_logged(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    quotes: dict[str, str] | None,
    answer: str | None,
    expected: str,
) -> None:
    write_gold(tmp_path, [P1], SPLIT_GOLD, quotes)
    answers = [answer_line(qid, answer=answer) for qid in ("q002", "q003")]
    run = write_run(tmp_path, answers, split="heldout")
    code, out, data = report(tmp_path, capsys, run)
    assert (code, errors(out), data) == (
        1,
        [f"refused: a held-out report must be complete, but {expected}"],
        {},
    )
    assert not (tmp_path / "gold" / "heldout_log.jsonl").exists()


def test_a_manifest_whose_fingerprint_doesnt_match_its_configuration_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_gold(tmp_path, [P1], SPLIT_GOLD)
    run = heldout_run(tmp_path, "r1", "claude-haiku-5-5")
    manifest = json.loads((run / "manifest.json").read_text())
    manifest["config"]["model"] = "claude-sonnet-5-5"
    (run / "manifest.json").write_text(json.dumps(manifest))
    code, out, _ = report(tmp_path, capsys, run)
    assert (code, errors(out)) == (
        1,
        ["refused: manifest.json's fingerprint doesn't match its configuration"],
    )


def test_with_several_graders_one_must_be_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_gold(tmp_path, [P1, P2], GRADED_QUESTIONS)
    judge = [
        grade("s1", "correct", [True]),
        grade("s2", "correct", [True]),
        grade("m1", "correct", [True]),
        grade("u2", "correct"),
        grade("h1", "correct"),
    ]
    run = write_run(
        tmp_path, GRADED_ANSWERS, grades={"owner": OWNER_GRADES, "claude-sonnet-5-5": judge}
    )
    code, out, data = report(tmp_path, capsys, run)
    assert (code, errors(out), data) == (
        1,
        ["refused: several grades files (claude-sonnet-5-5, owner); choose one with --grader"],
        {},
    )
    code, _, data = report(tmp_path, capsys, run, "--grader", "claude-sonnet-5-5")
    assert code == 0
    assert data["grader"] == "claude-sonnet-5-5"
    assert metric(data, "overall", "correctness") == 0.75  # m2 abstained; the judge passed the rest


@pytest.mark.parametrize(
    ("grades", "expected"),
    [
        pytest.param(
            [g for g in OWNER_GRADES if g["id"] != "s2"],
            "refused: grades/owner.jsonl has no grade for s2",
            id="missing a question",
        ),
        pytest.param(
            [grade("s1", "correct", [True, True]), *OWNER_GRADES[1:]],
            "refused: grades/owner.jsonl grades citations [0, 1] of s1, but the answer has [0]",
            id="citation indexes differ",
        ),
        pytest.param(
            [*OWNER_GRADES, grade("m2", "correct")],
            "refused: grades/owner.jsonl grades m2, which has no answer",
            id="grade for an abstained question",
        ),
    ],
)
def test_an_incomplete_grades_file_is_refused(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    grades: list[dict[str, object]],
    expected: str,
) -> None:
    write_gold(tmp_path, [P1, P2], GRADED_QUESTIONS)
    run = write_run(tmp_path, GRADED_ANSWERS, grades={"owner": grades})
    code, out, data = report(tmp_path, capsys, run)
    assert (code, errors(out), data) == (1, [expected], {})


def test_without_local_quotes_recall_is_not_computed_and_the_rest_is(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_gold(tmp_path, [P1, P2], GRADED_QUESTIONS)  # no evidence.local.jsonl
    run = write_run(tmp_path, GRADED_ANSWERS, grades={"owner": OWNER_GRADES})
    code, out, data = report(tmp_path, capsys, run)
    assert code == 0
    assert metric(data, "overall", "recall@10") == "not computed"
    assert metric(data, "overall", "correctness") == 0.375
    assert "recall@10: not computed" in "\n".join(out)


def test_a_run_without_grades_reports_answer_metrics_as_not_graded(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_gold(tmp_path, [P1, P2], GRADED_QUESTIONS)
    code, _, data = report(tmp_path, capsys, write_run(tmp_path, GRADED_ANSWERS))
    assert code == 0
    assert metric(data, "overall", "correctness") == "not graded"
    assert metric(data, "overall", "citation_precision") == "not graded"
    assert metric(data, "overall", "false_abstention") == 0.25
    assert row(data, "all answers") == {"citation_precision": "not graded"}


def test_a_grades_file_is_jsonl(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_gold(tmp_path, [P1], [question("q1")])
    run = write_run(tmp_path, [answer_line("q1")])
    write_jsonl(run / "grades" / "owner.jsonl", [{"id": "q1", "correctness": "great"}])
    code, out, _ = report(tmp_path, capsys, run)
    assert code == 1
    assert errors(out) == [
        "refused: grades/owner.jsonl:1: missing field 'citations'",
        "refused: grades/owner.jsonl:1: correctness must be one of correct, partial, incorrect, "
        "not 'great'",
    ]
