"""An escalator that fails to run is not called again in the same run (REQ-012 of SPEC.md)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from autodev.agents import AgentResult
from autodev.runner import RunOptions, run
from autodev.tasks import BLOCKED, DONE, Task, load_spec, load_state

GOOD = {"calc.py": "def add(a, b):\n    return a + b\n"}
WRONG = {"calc.py": "def add(a, b):\n    return a - b\n"}
GOOD_MUL = {"mul.py": "def mul(a, b):\n    return a * b\n"}


def sh(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """Two independent tasks (no deps), one local attempt each."""
    sh(tmp_path, "init", "-q", "-b", "main")
    sh(tmp_path, "config", "user.email", "t@example.com")
    sh(tmp_path, "config", "user.name", "test")
    ad = tmp_path / ".autodev"
    ad.mkdir()
    (ad / ".gitignore").write_text("state/\n")
    (tmp_path / "check_add.py").write_text("from calc import add\nassert add(2, 3) == 5\n")
    (tmp_path / "check_mul.py").write_text("from mul import mul\nassert mul(2, 3) == 6\n")
    tasks = [
        {"id": "T1", "title": "add", "files": ["calc.py"], "instructions": "add",
         "verify": "python check_add.py", "max_local_attempts": 1},
        {"id": "T2", "title": "mul", "files": ["mul.py"], "instructions": "mul",
         "verify": "python check_mul.py", "max_local_attempts": 1},
    ]  # fmt: skip
    (ad / "tasks.json").write_text(json.dumps({"project": "t", "tasks": tasks}))
    sh(tmp_path, "add", "-A")
    sh(tmp_path, "commit", "-qm", "init")
    return tmp_path


class Agent:
    """Per task id: (exit_code, output, files to write)."""

    def __init__(self, name: str, plan: dict[str, tuple[int, str, dict]]) -> None:
        self.name, self.plan = name, plan
        self.calls: list[str] = []

    def run(self, root: Path, task: Task, prompt: str, timeout: int) -> AgentResult:
        self.calls.append(task.id)
        code, out, writes = self.plan.get(task.id, (0, "", {}))
        for path, content in writes.items():
            (root / path).write_text(content)
        return AgentResult(code, out)


def progress(root: Path) -> str:
    return (root / ".autodev" / "state" / "PROGRESS.md").read_text(encoding="utf-8")


def test_runoptions_field() -> None:
    assert RunOptions().escalation_disabled == "", "RunOptions needs escalation_disabled=''"


def test_agent_error_disables_escalation_for_the_run(repo: Path) -> None:
    broken = Agent("copilot", {t: (1, "Execution failed: not logged in", {}) for t in ("T1", "T2")})
    opts = RunOptions(max_escalations=5, verify_timeout=60)
    state = run(repo, load_spec(repo), Agent("local", {}), broken, opts)

    assert broken.calls == ["T1"], (
        f"after the escalator fails to run (agent-error) it must not be called again: {broken.calls}"
    )
    assert opts.escalation_disabled == "copilot failed to run", opts.escalation_disabled
    assert state.escalations == 1, f"only one escalation was attempted, got {state.escalations}"
    t2 = state.get("T2")
    assert t2.status == BLOCKED
    assert t2.reason == "local attempts failed; escalation disabled: copilot failed to run", (
        f"T2 reason was {t2.reason!r}"
    )
    log = progress(repo)
    want = (
        "  no more escalations this run: copilot failed to run; "
        "see .autodev/state/prompts/T1.copilot.out.txt"
    )
    assert want in log, f"PROGRESS.md must contain:\n{want}\ngot:\n{log}"


def test_failed_fix_does_not_disable_escalation(repo: Path) -> None:
    esc = Agent("copilot", {"T1": (0, "DONE: tried", WRONG), "T2": (0, "DONE", GOOD_MUL)})
    opts = RunOptions(max_escalations=5, verify_timeout=60)
    state = run(repo, load_spec(repo), Agent("local", {}), esc, opts)
    assert esc.calls == ["T1", "T2"], f"a wrong fix ('failed') must not disable escalation: {esc.calls}"
    assert opts.escalation_disabled == ""
    assert state.get("T1").status == BLOCKED
    assert state.get("T2").status == DONE


def test_no_diff_does_not_disable_escalation(repo: Path) -> None:
    esc = Agent("copilot", {"T1": (0, "nothing to do", {}), "T2": (0, "DONE", GOOD_MUL)})
    state = run(repo, load_spec(repo), Agent("local", {}), esc, RunOptions(max_escalations=5))
    assert esc.calls == ["T1", "T2"], f"'no-diff' must not disable escalation: {esc.calls}"
    assert state.get("T2").status == DONE


def test_new_run_escalates_again(repo: Path) -> None:
    broken = Agent("copilot", {"T1": (1, "Execution failed: not logged in", {})})
    run(repo, load_spec(repo), Agent("local", {}), broken, RunOptions(max_escalations=5))
    st = load_state(repo)
    for tid in ("T1", "T2"):
        s = st.get(tid)
        s.status, s.reason, s.attempts, s.escalated = "todo", "", 0, False
    from autodev.tasks import save_state

    save_state(repo, st)
    fixed = Agent("copilot", {"T1": (0, "DONE", GOOD), "T2": (0, "DONE", GOOD_MUL)})
    state = run(repo, load_spec(repo), Agent("local", {}), fixed, RunOptions(max_escalations=5))
    assert fixed.calls == ["T1", "T2"], "a fresh run (fresh RunOptions) escalates again"
    assert state.get("T1").status == DONE and state.get("T2").status == DONE
