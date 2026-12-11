"""Measured prompts: spec 002, AC6, and CLAUDE.md's "fails a test until it's measured again"."""

import hashlib
import json
from pathlib import Path

from papyr.evaluation.measured import stale_prompts

ROOT = Path(__file__).resolve().parents[2]
PROMPT = "src/papyr/answering/prompts/answer_v1.md"


def test_every_measured_prompt_in_the_repository_is_unchanged() -> None:
    assert stale_prompts(ROOT) == []


def test_a_changed_or_missing_measured_prompt_is_named(tmp_path: Path) -> None:
    prompt = tmp_path / PROMPT
    prompt.parent.mkdir(parents=True)
    prompt.write_text("Answer from the passages.\n")
    record = tmp_path / "evals/answering/measured_prompt.json"
    record.parent.mkdir(parents=True)
    digest = hashlib.sha256(prompt.read_bytes()).hexdigest()
    record.write_text(json.dumps({"prompt_files": {PROMPT: digest}, "run": "r1"}))
    assert stale_prompts(tmp_path) == []

    prompt.write_text("Answer from the passages!\n")
    assert stale_prompts(tmp_path) == [
        f"evals/answering/measured_prompt.json: {PROMPT} changed since run r1; measure it again"
    ]

    prompt.unlink()
    assert stale_prompts(tmp_path) == [
        f"evals/answering/measured_prompt.json: {PROMPT} no longer exists; measure its replacement"
    ]
