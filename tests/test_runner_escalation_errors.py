"""The runner saves agent output and logs why an escalation failed (REQ-011 of SPEC.md)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from autodev.agents import AgentResult
from autodev.runner import Outcome, RunOptions, run
from autodev.tasks import BLOCKED, Task, load_spec, load_state

WRONG = "def add(a, b):\n    return a - b\n"
REASON = 'Execution failed: Model "no-such-model" is not available.'


def sh(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    sh(tmp_path, "init", "-q", "-b", "main")
    sh(tmp_path, "config", "user.email", "t@example.com")
    sh(tmp_path, "config", "user.name", "test")
    ad = tmp_path / ".autodev"
    ad.mkdir()
    (ad / ".gitignore").write_text("state/\n")
    (tmp_path / "check_add.py").write_text("from calc import add\nassert add(2, 3) == 5\n")
    task = {
        "id": "T1",
        "title": "add",
        "files": ["calc.py"],
        "instructions": "implement add",
        "verify": "python check_add.py",
        "max_local_attempts": 1,
    }
    (ad / "tasks.json").write_text(json.dumps({"project": "t", "tasks": [task]}))
    sh(tmp_path, "add", "-A")
    sh(tmp_path, "commit", "-qm", "init")
    return tmp_path


class Agent:
    """Writes `writes` (if any), then returns `exit_code` and `output`."""

    def __init__(self, name: str, exit_code: int, output: str, writes: dict | None = None):
        self.name, self.exit_code, self.output, self.writes = name, exit_code, output, writes or {}
        self.calls: list[str] = []

    def run(self, root: Path, task: Task, prompt: str, timeout: int) -> AgentResult:
        self.calls.append(task.id)
        for path, content in self.writes.items():
            (root / path).write_text(content)
        return AgentResult(self.exit_code, self.output)


def progress(root: Path) -> str:
    return (root / ".autodev" / "state" / "PROGRESS.md").read_text(encoding="utf-8")


def test_outcome_has_new_fields() -> None:
    o = Outcome(False, "failed")
    assert o.agent_tail == "" and o.exit_code == 0, "Outcome needs agent_tail='' and exit_code=0"


def test_agent_output_is_saved(repo: Path) -> None:
    local = Agent("local", 0, "local said hello\n")
    esc = Agent("copilot", 1, f"banner line\n{REASON}\n\n")
    run(repo, load_spec(repo), local, esc, RunOptions(max_escalations=1, verify_timeout=60))
    prompts = repo / ".autodev" / "state" / "prompts"
    local_out = prompts / "T1.local.out.txt"
    esc_out = prompts / "T1.copilot.out.txt"
    assert local_out.is_file(), f"attempt() must write the agent output to {local_out}"
    assert local_out.read_text(encoding="utf-8") == "local said hello\n"
    assert esc_out.read_text(encoding="utf-8") == f"banner line\n{REASON}\n\n", (
        f"the escalator's full output must be saved to {esc_out}"
    )


def test_failed_escalation_logs_exit_code_and_last_line(repo: Path) -> None:
    esc = Agent("copilot", 1, f"banner line\n{REASON}\n\n")
    run(repo, load_spec(repo), Agent("local", 0, ""), esc, RunOptions(max_escalations=1))
    log = progress(repo)
    assert f"  copilot exited 1: {REASON}" in log, (
        f"PROGRESS.md must contain '  copilot exited 1: {REASON}':\n{log}"
    )
    t1 = load_state(repo).get("T1")
    assert t1.status == BLOCKED
    assert t1.reason == f"escalation failed: agent-error {REASON}", (
        f"reason must be 'escalation failed: <kind> <summary or agent_tail>', got {t1.reason!r}"
    )
    esc_log = (repo / ".autodev" / "state" / "escalations.log").read_text(encoding="utf-8")
    assert esc_log.rstrip("\n").split("\t")[-1] == REASON, (
        f"escalations.log lines must end with a tab and the agent's last line:\n{esc_log!r}"
    )


def test_failed_escalation_prefers_stuck_summary(repo: Path) -> None:
    esc = Agent("copilot", 0, "STUCK: cannot import calc\nmore text\n", writes={"calc.py": WRONG})
    run(repo, load_spec(repo), Agent("local", 0, ""), esc, RunOptions(max_escalations=1))
    t1 = load_state(repo).get("T1")
    assert t1.reason == "escalation failed: failed STUCK: cannot import calc", t1.reason
    assert "  copilot exited 0: more text" in progress(repo), progress(repo)


def test_long_last_line_is_cut_to_200(repo: Path) -> None:
    esc = Agent("copilot", 1, "x" * 500 + "\n")
    run(repo, load_spec(repo), Agent("local", 0, ""), esc, RunOptions(max_escalations=1))
    assert f"  copilot exited 1: {'x' * 200}\n" in progress(repo), "agent_tail is cut to 200 chars"
