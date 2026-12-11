"""AC4 and AC5: the review gate allows `gh pr create` only after the reviewer passed HEAD.

The hook runs as Claude Code runs it: `python3 review_gate.py record|check`, the event's JSON on
stdin, in a temporary git repository with its own remote. Reviews are recorded only through
`record`, from transcripts in Claude Code's JSONL format. Git and the hook run with every `GIT_*`
variable removed, so nothing here can touch the real repository, even from inside a git hook.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import pytest

# Found relative to this file, so a mutant's copy of the repository tests its own hook.
HOOK = Path(__file__).resolve().parents[2] / ".claude" / "hooks" / "review_gate.py"


def system_python() -> str:
    """The first python3 on PATH outside this environment: Claude Code runs the hook with the
    system interpreter, which may be older than the project's (3.12 on CI's runner)."""
    own = Path(sys.prefix) / "bin"
    path = os.pathsep.join(
        entry for entry in os.environ.get("PATH", "").split(os.pathsep) if Path(entry) != own
    )
    return shutil.which("python3", path=path) or "python3"


PYTHON = system_python()
GIT = shutil.which("git") or "git"
CREATE = "gh pr create --title 'x'"


def clean_env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        [GIT, *args], cwd=cwd, env=clean_env(), capture_output=True, text=True, check=True
    ).stdout.strip()


@dataclass
class Repo:
    path: Path
    transcripts: Path

    def commit(self, message: str) -> str:
        (self.path / "file.txt").write_text(message)
        git(self.path, "add", "file.txt")
        git(self.path, "commit", "-q", "-m", message)
        return git(self.path, "rev-parse", "HEAD")

    def record(self, *runs: str, agent: str = "code-reviewer") -> None:
        """Records a review whose transcript holds one run per final report."""
        transcript = self.transcripts / f"review-{len(list(self.transcripts.iterdir()))}.jsonl"
        lines = []
        for report in runs:
            prompt = {"role": "user", "content": "Review the branch."}
            reply = {"role": "assistant", "content": [{"type": "text", "text": report}]}
            lines += [json.dumps({"message": prompt}), json.dumps({"message": reply})]
        transcript.write_text("\n".join(lines) + "\n")
        event = {
            "agent_type": agent,
            "agent_transcript_path": str(transcript),
            "cwd": str(self.path),
        }
        result = run_hook("record", event, self.path)
        assert (result.returncode, result.stdout) == (0, "")


def run_hook(mode: str, event: Mapping[str, object], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PYTHON, str(HOOK), mode],
        input=json.dumps(event),
        cwd=cwd,
        env=clean_env(),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def check(command: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return run_hook("check", {"tool_input": {"command": command}, "cwd": str(cwd)}, cwd)


def assert_allowed(result: subprocess.CompletedProcess[str]) -> None:
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def assert_denied(result: subprocess.CompletedProcess[str], words: str) -> None:
    assert (result.returncode, result.stderr) == (0, "")
    output = json.loads(result.stdout)
    reason = output["hookSpecificOutput"].pop("permissionDecisionReason")
    assert output == {
        "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny"}
    }
    assert words in reason


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    remote = tmp_path / "remote.git"
    path = tmp_path / "repo"
    transcripts = tmp_path / "transcripts"
    transcripts.mkdir()
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(tmp_path, "-c", "init.defaultBranch=main", "init", "-q", str(path))
    for key, value in [
        ("user.name", "Test"),
        ("user.email", "test@example.invalid"),
        ("commit.gpgsign", "false"),
    ]:
        git(path, "config", key, value)
    git(path, "remote", "add", "origin", str(remote))
    repo = Repo(path, transcripts)
    repo.commit("first")
    git(path, "push", "-q", "-u", "origin", "main")
    return repo


def ready(sha: str) -> str:
    return f"Looks good.\n\nVERDICT: READY {sha}"


def fix_first(sha: str) -> str:
    return f"One blocker.\n\nVERDICT: FIX FIRST {sha}"


def test_unrelated_command_is_allowed(repo: Repo) -> None:
    assert_allowed(check("git status", repo.path))


def test_create_is_allowed_after_ready_for_head(repo: Repo) -> None:
    head = repo.commit("second")
    repo.record(ready(head))
    assert_allowed(check("gh pr create --title 'x' --body-file b.md", repo.path))


def test_create_is_denied_without_a_review(repo: Repo) -> None:
    assert_denied(check("gh pr create --title 'x' --body-file b.md", repo.path), "hasn't passed")


def test_ready_for_an_older_commit_only_is_denied(repo: Repo) -> None:
    older = git(repo.path, "rev-parse", "HEAD")
    head = repo.commit("second")
    # The report mentions HEAD's SHA too, so the hook's quick skip doesn't hide a wrong match.
    repo.record(f"Compared with {head}.\n\n{ready(older)}")
    assert_denied(check("gh pr create --title 'x' --body-file b.md", repo.path), "hasn't passed")


def test_fix_first_for_head_sticks_after_a_later_ready(repo: Repo) -> None:
    head = repo.commit("second")
    repo.record(ready(head), fix_first(head))
    assert_denied(check("gh pr create --title 'x' --body-file b.md", repo.path), "FIX FIRST")


@pytest.mark.parametrize(
    ("command", "words"),
    [
        pytest.param("gh pr new --title 'x'", "hasn't passed", id="alias"),
        pytest.param("gh pr 'create' --title 'x'", "on its own", id="quoted subcommand"),
    ],
)
def test_disguised_create_without_review_is_denied(repo: Repo, command: str, words: str) -> None:
    assert_denied(check(command, repo.path), words)


@pytest.mark.parametrize(
    "command",
    [
        pytest.param("gh -R o/r pr create --title 'x'", id="-R"),
        pytest.param("gh api graphql -f query=x", id="graphql"),
        pytest.param("gh api repos/o/r/pulls -f title=x", id="api pulls"),
        pytest.param(f"{CREATE} && git push", id="chained"),
        pytest.param(f"cd sub && {CREATE}", id="cd"),
        pytest.param("gh pr create --head other --title 'x'", id="--head other"),
    ],
)
def test_create_not_on_its_own_is_denied_even_after_ready(repo: Repo, command: str) -> None:
    repo.record(ready(repo.commit("second")))
    assert_denied(check(command, repo.path), "on its own")


def test_command_only_mentioning_create_is_denied(repo: Repo) -> None:
    repo.record(ready(repo.commit("second")))
    assert_denied(check('git commit -m "then gh pr create"', repo.path), "only mentions opening")


def test_create_is_denied_when_remote_is_ahead_of_head(repo: Repo) -> None:
    repo.commit("second")
    git(repo.path, "push", "-q")
    git(repo.path, "reset", "-q", "--hard", "HEAD~1")
    repo.record(ready(git(repo.path, "rev-parse", "HEAD")))
    assert_denied(check(CREATE, repo.path), "remote has commits")


def test_create_outside_a_git_repository_is_denied(tmp_path: Path) -> None:
    outside = tmp_path / "not-a-repo"
    outside.mkdir()
    assert_denied(check(CREATE, outside), "failed while checking")


def test_ready_from_the_reviewer_allows_create(repo: Repo) -> None:
    repo.record(ready(repo.commit("second")))
    assert_allowed(check(CREATE, repo.path))


def test_ready_from_another_agent_is_not_recorded(repo: Repo) -> None:
    repo.record(ready(repo.commit("second")), agent="general-purpose")
    assert_denied(check(CREATE, repo.path), "hasn't passed")
