"""End-to-end smoke test: `autodev run` escalates a stuck task to a fake GitHub Copilot CLI.

The fake OpenCode does nothing (so local attempts fail with no diff). The fake `copilot`
writes the fix and records its argv. Everything goes through autodev.cli.main.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from autodev.cli import main
from autodev.tasks import DONE, load_state

GOOD = "def add(a, b):\n    return a + b\n"

FAKE_OPENCODE = "import sys\nprint('local model did nothing')\nsys.exit(0)\n"

FAKE_COPILOT = """\
import json, os, sys
with open(os.environ["FAKE_COPILOT_LOG"], "w", encoding="utf-8") as f:
    json.dump(sys.argv[1:], f)
with open("calc.py", "w", encoding="utf-8") as f:
    f.write({good!r})
print("DONE: wrote calc.py")
"""


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=True
    ).stdout


def make_exe(bin_dir: Path, name: str, source: str) -> str:
    """A runnable wrapper around a Python script (.bat on Windows, sh elsewhere)."""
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
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "copilot-argv.json"
    monkeypatch.setenv("AUTODEV_OPENCODE", make_exe(bin_dir, "opencode", FAKE_OPENCODE))
    copilot = make_exe(bin_dir, "copilot", FAKE_COPILOT.format(good=GOOD))
    monkeypatch.setenv("AUTODEV_COPILOT", copilot)
    monkeypatch.setenv("FAKE_COPILOT_LOG", str(log))
    monkeypatch.delenv("AUTODEV_CLAUDE", raising=False)

    root = tmp_path / "proj"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "test")
    ad = root / ".autodev"
    ad.mkdir()
    (ad / ".gitignore").write_text("state/\n", encoding="utf-8")
    (root / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    (root / "check_add.py").write_text(
        "from calc import add\nassert add(2, 3) == 5, 'add(2, 3) must be 5'\n", encoding="utf-8"
    )
    tasks = {
        "project": "e2e",
        "final_verify": "python check_add.py",
        "tasks": [
            {
                "id": "T1",
                "title": "add",
                "files": ["calc.py"],
                "instructions": "Create calc.py with add(a, b) returning a + b.",
                "verify": "python check_add.py",
                "max_local_attempts": 2,
            }
        ],
    }
    (ad / "tasks.json").write_text(json.dumps(tasks), encoding="utf-8")
    return root, ad, log


def commit_all(root: Path) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")


@pytest.mark.parametrize("how", ["config", "flag"])
def test_run_escalates_to_copilot(setup, how: str) -> None:
    root, ad, log = setup
    cfg = {"max_escalations": 1, "local_timeout": 120, "claude_timeout": 120, "verify_timeout": 120}
    if how == "config":
        cfg["escalator"] = "copilot"
    (ad / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    commit_all(root)

    argv = ["-C", str(root), "run"] + (["--escalator", "copilot"] if how == "flag" else [])
    code = main(argv)

    state = load_state(root)
    t1 = state.get("T1")
    progress = (ad / "state" / "PROGRESS.md").read_text(encoding="utf-8")
    assert code == 0, f"autodev run should succeed; PROGRESS.md:\n{progress}"
    assert t1.status == DONE, f"T1 should be done, got {t1.status}: {t1.reason}"
    assert t1.escalated, "T1 should have been escalated after the local agent did nothing"
    assert "escalated" in t1.reason
    assert "escalating to copilot" in progress, f"expected escalation to copilot:\n{progress}"
    assert state.escalations == 1

    assert (ad / "state" / "prompts" / "T1.copilot.md").is_file(), "prompt file not written"
    assert log.is_file(), "the fake copilot was never called"
    args = json.loads(log.read_text(encoding="utf-8"))
    assert args[0] == "-p", f"first argument must be -p: {args}"
    assert "T1.copilot.md" in args[1], f"-p text must name the prompt file: {args[1]}"
    i = args.index("--deny-tool")
    assert args[i + 1] == "shell(git:*)", f"all git subcommands must be denied: {args}"

    assert git(root, "show", "HEAD:calc.py").replace("\r\n", "\n") == GOOD, "fix not committed"
    assert git(root, "status", "--porcelain").strip() == "", "working tree should be clean"
    report = (ad / "state" / "REPORT.md").read_text(encoding="utf-8")
    assert "Final verify: PASS" in report, report
    assert "Escalation cost" in report, report
