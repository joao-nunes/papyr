"""AC6: mutation testing catches what it should, and never touches the live tree.

Each test builds a small git repository, writes mutants for it, and runs `scripts/mutate.py` on
it with `--repo` and `--mutants`. That `make mutate` reports M1 to M9 killed is checked by running
it (the developer guide's workflow), not here: it would run the whole suite inside the suite.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MUTATE = ROOT / "scripts" / "mutate.py"
GIT = shutil.which("git") or "git"
IDENTITY = ["-c", "user.name=T", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]


def pytest_config() -> str:
    """This repository's [tool.pytest.ini_options], so the example fails if it lacks
    `pythonpath = ["src"]`."""
    text = (ROOT / "pyproject.toml").read_text()
    match = re.search(r"^\[tool\.pytest\.ini_options\]\n(?:(?!\[).*\n?)*", text, re.MULTILINE)
    assert match
    return match.group(0)


def make_repo(path: Path, files: dict[str, str]) -> Path:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    files = {"pyproject.toml": pytest_config(), **files}
    for name, content in files.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(content)
    for args in (
        ["init", "-q"],
        ["add", "."],
        [*IDENTITY, "commit", "-q", "-m", "init"],
    ):
        subprocess.run([GIT, *args], cwd=path, env=env, check=True, capture_output=True)
    return path


def mutant(name: str, file: str, find: str, replace: str, tests: list[str]) -> dict[str, object]:
    return {"name": name, "file": file, "find": find, "replace": replace, "tests": tests}


def start(repo: Path, mutants: list[dict[str, object]], *extra: str) -> subprocess.Popen[str]:
    spec = repo.parent / "mutants.json"
    spec.write_text(json.dumps(mutants))
    return subprocess.Popen(
        [sys.executable, str(MUTATE), "--repo", str(repo), "--mutants", str(spec), *extra],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def run(repo: Path, mutants: list[dict[str, object]], *extra: str) -> tuple[int, str]:
    process = start(repo, mutants, *extra)
    output, _ = process.communicate(timeout=120)
    return process.returncode, output


def status(output: str, name: str) -> str:
    match = re.search(rf"^{re.escape(name)}: (\w+)", output, re.MULTILINE)
    assert match, output
    return match.group(1)


CALC = "def double(x: int) -> int:\n    return x * 2  # doubles x\n"
# The bytecode check makes a lost PYTHONDONTWRITEBYTECODE fail every time: otherwise a stale .pyc
# makes a same-length mutation survive only when it lands within a second of the baseline.
CALC_TEST = (
    "import sys\n\nfrom calc import double\n\n\ndef test_double() -> None:\n"
    "    assert sys.flags.dont_write_bytecode\n    assert double(2) == 4\n"
)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    return make_repo(
        path,
        {
            "src/calc.py": CALC,
            "tests/test_calc.py": CALC_TEST,
            "tests/test_failing.py": "def test_fails() -> None:\n    assert False\n",
        },
    )


def test_a_caught_mutant_is_killed(repo: Path) -> None:
    code, output = run(repo, [mutant("K", "src/calc.py", "x * 2", "x * 3", ["tests/test_calc.py"])])
    assert (code, status(output, "K")) == (0, "killed"), output


def test_an_uncaught_mutant_survives(repo: Path) -> None:
    code, output = run(
        repo, [mutant("S", "src/calc.py", "# doubles x", "# triples x", ["tests/test_calc.py"])]
    )
    assert code != 0
    assert status(output, "S") == "survived"


@pytest.mark.parametrize(
    "mutation",
    [
        pytest.param(mutant("B", "src/calc.py", "x", "y", ["tests/test_calc.py"]), id="twice"),
        pytest.param(mutant("B", "src/calc.py", "nope", "y", ["tests/test_calc.py"]), id="absent"),
        pytest.param(
            mutant("B", "src/calc.py", "x * 2", "x * 3", ["tests/test_missing.py"]),
            id="missing test path",
        ),
        pytest.param(
            mutant("B", "src/calc.py", "x * 2", "x * 3", ["tests/test_failing.py"]),
            id="failing baseline",
        ),
        pytest.param(
            mutant(
                "B",
                "tests/test_calc.py",
                "from calc import",
                "from calc_gone import",
                ["tests/test_calc.py"],
            ),
            id="import error",
        ),
    ],
)
def test_a_mutant_that_proves_nothing_is_broken(repo: Path, mutation: dict[str, object]) -> None:
    code, output = run(repo, [mutation])
    assert code != 0
    assert status(output, "B") == "broken"


def test_a_mutant_outside_the_repository_is_broken_and_never_applied(repo: Path) -> None:
    # An absolute path is how a mistaken mutant would reach the live tree.
    outside = repo.parent / "outside.py"
    outside.write_text("X = 1\n")
    code, output = run(repo, [mutant("O", str(outside), "X = 1", "X = 2", ["tests/test_calc.py"])])
    assert code != 0
    assert status(output, "O") == "broken"
    assert outside.read_text() == "X = 1\n"


def test_a_mutant_in_the_package_runs_against_the_copy(tmp_path: Path) -> None:
    # The live environment has the real `papyr` installed; without `pythonpath = ["src"]` the
    # test would import it, find no `answer`, and the mutant would be broken, not killed.
    repo = make_repo(
        tmp_path,
        {
            "src/papyr/__init__.py": "def answer() -> int:\n    return 42\n",
            "tests/test_answer.py": (
                "from papyr import answer\n\n\ndef test_answer() -> None:\n"
                "    assert answer() == 42\n"
            ),
        },
    )
    code, output = run(
        repo, [mutant("P", "src/papyr/__init__.py", "42", "41", ["tests/test_answer.py"])]
    )
    assert (code, status(output, "P")) == (0, "killed"), output


def alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except FileNotFoundError:
        return False
    return state != "Z"  # a zombie has already exited


def test_a_hanging_run_is_stopped_with_its_children(tmp_path: Path) -> None:
    pid_file = tmp_path / "child.pid"
    sleeper = (
        f"import os, time; open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
    )
    test = (
        "import subprocess\nimport sys\n\nHANG = False\n\n\ndef test_hang() -> None:\n"
        f"    if HANG:\n        subprocess.run([sys.executable, '-c', {sleeper!r}])\n"
    )
    repo = make_repo(tmp_path / "repo", {"tests/test_hang.py": test})
    began = time.monotonic()
    code, output = run(
        repo,
        [mutant("T", "tests/test_hang.py", "HANG = False", "HANG = True", ["tests/test_hang.py"])],
        "--timeout",
        "5",
    )
    elapsed = time.monotonic() - began
    assert code != 0
    assert status(output, "T") == "broken"
    assert elapsed < 15
    assert not alive(int(pid_file.read_text()))


def snapshot(repo: Path) -> tuple[dict[str, str], str]:
    files = {
        str(path.relative_to(repo)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(repo.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(repo).parts
    }
    porcelain = subprocess.run(
        [GIT, "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout
    return files, porcelain


@pytest.mark.parametrize("stop", [signal.SIGINT, signal.SIGKILL], ids=["SIGINT", "SIGKILL"])
def test_the_live_tree_is_never_touched(tmp_path: Path, stop: signal.Signals) -> None:
    slow = "import time\n\n\ndef test_slow() -> None:\n    time.sleep(3)\n    assert 1 + 1 == 2\n"
    repo = make_repo(tmp_path / "repo", {"tests/test_slow.py": slow})
    (repo / "untracked.txt").write_text("not committed")
    before = snapshot(repo)
    process = start(
        repo, [mutant("L", "tests/test_slow.py", "1 + 1", "1 + 2", ["tests/test_slow.py"])]
    )
    time.sleep(4)  # the baseline has finished and the mutated run is under way
    assert snapshot(repo) == before
    process.send_signal(stop)
    process.communicate(timeout=60)
    assert snapshot(repo) == before
