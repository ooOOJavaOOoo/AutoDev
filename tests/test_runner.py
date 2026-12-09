"""Runner behaviour with fake agents against real temporary git repos."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from autodev.agents import AgentResult
from autodev.runner import RunOptions, run
from autodev.tasks import BLOCKED, DONE, Task, load_spec, load_state

GOOD = "def add(a, b):\n    return a + b\n"
WRONG = "def add(a, b):\n    return a - b\n"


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
    (tmp_path / "check_add.py").write_text(
        "from calc import add\nassert add(2, 3) == 5, f'add(2,3) returned {add(2,3)}'\n"
    )
    (tmp_path / "check_mul.py").write_text("from mul import mul\nassert mul(2, 3) == 6\n")
    tasks = {
        "project": "t",
        "final_verify": "python check_add.py",
        "tasks": [
            {
                "id": "T1",
                "title": "add",
                "files": ["calc.py"],
                "instructions": "implement add",
                "verify": "python check_add.py",
                "max_local_attempts": 3,
            },
            {
                "id": "T2",
                "title": "mul",
                "deps": ["T1"],
                "files": ["mul.py"],
                "instructions": "implement mul",
                "verify": "python check_mul.py",
            },
        ],
    }
    (ad / "tasks.json").write_text(json.dumps(tasks))
    sh(tmp_path, "add", "-A")
    sh(tmp_path, "commit", "-qm", "init")
    return tmp_path


class FakeAgent:
    def __init__(self, name: str, writes: dict[str, dict[str, str]]) -> None:
        self.name = name
        self.writes = writes  # task id -> {path: content}
        self.calls: list[str] = []

    def run(self, root: Path, task: Task, prompt: str, timeout: int) -> AgentResult:
        self.calls.append(task.id)
        for path, content in self.writes.get(task.id, {}).items():
            (root / path).write_text(content)
        return AgentResult(0, "DONE: wrote files", cost_usd=0.25 if self.name == "claude" else 0)


MUL = {"mul.py": "def mul(a, b):\n    return a * b\n"}
OPTS = RunOptions(max_escalations=2, verify_timeout=60)


def test_local_success_commits_each_task(repo: Path) -> None:
    local = FakeAgent("local", {"T1": {"calc.py": GOOD}, "T2": MUL})
    state = run(repo, load_spec(repo), local, None, OPTS)
    assert state.get("T1").status == DONE and state.get("T2").status == DONE
    assert local.calls == ["T1", "T2"], "each task should need exactly one attempt"
    log = sh(repo, "log", "--format=%s")
    assert "feat(T1): add" in log and "feat(T2): mul" in log
    assert sh(repo, "rev-parse", "--abbrev-ref", "HEAD").startswith("autodev/run-")
    report = (repo / ".autodev/state/REPORT.md").read_text()
    assert "Final verify: PASS" in report


def test_repeated_failure_stops_early_then_escalates(repo: Path) -> None:
    local = FakeAgent("local", {"T1": {"calc.py": WRONG}, "T2": MUL})
    claude = FakeAgent("claude", {"T1": {"calc.py": GOOD}})
    state = run(repo, load_spec(repo), local, claude, OPTS)
    assert local.calls.count("T1") == 2, "identical failure twice must stop local attempts"
    assert claude.calls == ["T1"]
    t1 = state.get("T1")
    assert t1.status == DONE and t1.escalated
    assert state.escalations == 1 and state.escalation_cost_usd == pytest.approx(0.25)
    assert state.get("T2").status == DONE, "work continues after an escalation"
    assert (repo / ".autodev/state/escalations.log").read_text().count("\tT1\t") == 1


def test_cap_blocks_task_and_its_dependents(repo: Path) -> None:
    local = FakeAgent("local", {"T1": {"calc.py": WRONG}, "T2": MUL})
    claude = FakeAgent("claude", {"T1": {"calc.py": GOOD}})
    state = run(repo, load_spec(repo), local, claude, RunOptions(max_escalations=0))
    assert claude.calls == []
    assert state.get("T1").status == BLOCKED
    assert state.get("T2").status == BLOCKED and "T1" in state.get("T2").reason
    assert not (repo / "calc.py").exists(), "failed attempts must be rolled back"
    assert sh(repo, "status", "--porcelain") == ""


def test_no_diff_twice_is_a_loop(repo: Path) -> None:
    local = FakeAgent("local", {})
    state = run(repo, load_spec(repo), local, None, OPTS)
    assert local.calls.count("T1") == 2
    assert state.get("T1").status == BLOCKED


def test_out_of_scope_edits_are_reverted(repo: Path) -> None:
    cheat = "print('tampered')\n"
    local = FakeAgent(
        "local",
        {"T1": {"calc.py": GOOD, "check_add.py": cheat, "scratch.txt": "x"}, "T2": MUL},
    )
    state = run(repo, load_spec(repo), local, None, OPTS)
    assert state.get("T1").status == DONE
    assert "tampered" not in (repo / "check_add.py").read_text(), "test file must be restored"
    assert not (repo / "scratch.txt").exists()


def test_task_already_satisfied_is_done_without_commit(repo: Path) -> None:
    (repo / "mul.py").write_text("def mul(a, b):\n    return a * b\n")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-qm", "mul already exists")
    state = run(repo, load_spec(repo), FakeAgent("local", {"T1": {"calc.py": GOOD}}), None, OPTS)
    assert state.get("T2").status == DONE, state.get("T2").reason
    assert "no changes needed" in state.get("T2").reason


def test_refuses_dirty_tree(repo: Path) -> None:
    (repo / "stray.py").write_text("x = 1\n")
    with pytest.raises(SystemExit, match="uncommitted"):
        run(repo, load_spec(repo), FakeAgent("local", {}), None, OPTS)


def test_state_survives_resume(repo: Path) -> None:
    first = RunOptions(max_escalations=0, verify_timeout=60, only="T1")
    run(repo, load_spec(repo), FakeAgent("local", {"T1": {"calc.py": GOOD}}), None, first)
    assert load_state(repo).get("T2").status == "todo", "--only must leave other tasks alone"
    assert load_state(repo).get("T1").status == DONE
    local = FakeAgent("local", {"T2": MUL})
    state = run(repo, load_spec(repo), local, None, OPTS)
    assert local.calls == ["T2"], "done tasks are not redone"
    assert state.get("T2").status == DONE
