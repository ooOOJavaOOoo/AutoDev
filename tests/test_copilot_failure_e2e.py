"""End-to-end: a Copilot CLI that cannot run is reported once and not retried for every task.

Reported bug: with Copilot as escalator, tasks never complete and the same files are created
and rolled back again and again, with no reason shown. The fake `copilot` here behaves like a
CLI that is not logged in: it prints one error line and exits 1 (Definition of usable, step 3).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from autodev.cli import main
from autodev.tasks import BLOCKED, load_state

FAKE_OPENCODE = "print('local model did nothing')\n"
FAKE_COPILOT = """\
import os, sys
with open(os.environ["FAKE_COPILOT_LOG"], "a", encoding="utf-8") as f:
    f.write("called\\n")
print("Execution failed: You are not logged in.")
sys.exit(1)
"""


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=True
    ).stdout


def make_exe(bin_dir: Path, name: str, source: str) -> str:
    script = bin_dir / f"{name}.py"
    script.write_text(source, encoding="utf-8")
    if sys.platform == "win32":
        exe = bin_dir / f"{name}.bat"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        exe = bin_dir / name
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        exe.chmod(0o755)
    return str(exe)


@pytest.fixture()
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "copilot-calls.txt"
    monkeypatch.setenv("AUTODEV_OPENCODE", make_exe(bin_dir, "opencode", FAKE_OPENCODE))
    monkeypatch.setenv("AUTODEV_COPILOT", make_exe(bin_dir, "copilot", FAKE_COPILOT))
    monkeypatch.setenv("FAKE_COPILOT_LOG", str(calls))

    root = tmp_path / "proj"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "test")
    ad = root / ".autodev"
    ad.mkdir()
    (ad / ".gitignore").write_text("state/\n", encoding="utf-8")
    (root / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    (root / "check_add.py").write_text("from calc import add\nassert add(2, 3) == 5\n")
    (root / "check_mul.py").write_text("from mul import mul\nassert mul(2, 3) == 6\n")
    tasks = [
        {"id": "T1", "title": "add", "files": ["calc.py"], "instructions": "add",
         "verify": "python check_add.py", "max_local_attempts": 1},
        {"id": "T2", "title": "mul", "files": ["mul.py"], "instructions": "mul",
         "verify": "python check_mul.py", "max_local_attempts": 1},
    ]  # fmt: skip
    (ad / "tasks.json").write_text(json.dumps({"project": "e2e", "tasks": tasks}))
    cfg = {"escalator": "copilot", "max_escalations": 5, "verify_timeout": 120}
    (ad / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    return root, calls


def test_broken_copilot_is_reported_and_not_retried(project: tuple[Path, Path]) -> None:
    root, calls = project
    code = main(["-C", str(root), "run"])

    progress = (root / ".autodev" / "state" / "PROGRESS.md").read_text(encoding="utf-8")
    assert code == 2, f"blocked tasks make `autodev run` return 2; PROGRESS.md:\n{progress}"
    assert "copilot exited 1: Execution failed: You are not logged in." in progress, (
        f"PROGRESS.md must show why Copilot failed:\n{progress}"
    )
    assert calls.read_text(encoding="utf-8").count("called") == 1, (
        f"Copilot must be called once, not once per task; PROGRESS.md:\n{progress}"
    )
    state = load_state(root)
    assert state.get("T1").status == BLOCKED
    assert state.get("T2").status == BLOCKED
    assert "escalation disabled: copilot failed to run" in state.get("T2").reason, (
        state.get("T2").reason
    )
    out = root / ".autodev" / "state" / "prompts" / "T1.copilot.out.txt"
    assert "You are not logged in." in out.read_text(encoding="utf-8"), f"{out} must hold the output"
    assert git(root, "status", "--porcelain").strip() == "", "failed attempts must be rolled back"
