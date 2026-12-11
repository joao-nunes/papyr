"""Measured prompts: one that changed since it was measured fails a test (CLAUDE.md, Prompts)."""

import hashlib
import json
from pathlib import Path


def stale_prompts(root: Path) -> list[str]:
    """One message per measured file that changed or disappeared since its measured run."""
    messages: list[str] = []
    for record_path in sorted(root.glob("evals/*/measured_prompt.json")):
        where = record_path.relative_to(root).as_posix()
        try:
            record = json.loads(record_path.read_text(encoding="utf-8"))
            files = record["prompt_files"]
            run = record["run"]
            if not isinstance(files, dict) or not isinstance(run, str):
                raise TypeError
        except json.JSONDecodeError, KeyError, TypeError:
            messages.append(f'{where}: expected {{"prompt_files": {{path: sha256}}, "run": id}}')
            continue
        for name, digest in sorted(files.items()):
            prompt = root / name
            if not prompt.is_file():
                messages.append(f"{where}: {name} no longer exists; measure its replacement")
            elif hashlib.sha256(prompt.read_bytes()).hexdigest() != digest:
                messages.append(f"{where}: {name} changed since run {run}; measure it again")
    return messages
