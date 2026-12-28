"""Only one of Claude Code / GitHub Copilot installed: init picks it, run explains what to do."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from autodev import agents, cli
from autodev.tasks import RunState

CLAUDE_MISSING = "Claude Code CLI not found; set AUTODEV_CLAUDE"
COPILOT_MISSING = "GitHub Copilot CLI not found; set AUTODEV_COPILOT"
NO_ESCALATE = "To run without escalation: `autodev run --no-escalate`."
runs: list = []  # calls to the replaced cli.run


def install(monkeypatch: pytest.MonkeyPatch, claude: bool, copilot: bool) -> None:
    """Pretend only the given CLIs are installed."""

    def lookup(found: bool, path: str, msg: str):
        def f() -> str:
            if found:
                return path
            raise FileNotFoundError(msg)

        return f

    monkeypatch.setattr(agents, "find_claude", lookup(claude, "C:/x/claude.exe", CLAUDE_MISSING))
    monkeypatch.setattr(
        agents, "find_copilot", lookup(copilot, "C:/x/copilot.exe", COPILOT_MISSING)
    )
    monkeypatch.setenv("AUTODEV_OPENCODE", "C:/x/opencode.exe")


def init_escalator(root: Path, *flags: str) -> str:
    assert cli.main(["-C", str(root), "init", *flags]) == 0
    return json.loads((root / ".autodev" / "config.json").read_text(encoding="utf-8"))["escalator"]


# autodev init picks the installed tool ----------------------------------


def test_init_claude_only(monkeypatch, tmp_path, capsys) -> None:
    install(monkeypatch, claude=True, copilot=False)
    assert init_escalator(tmp_path) == "claude"
    assert "Next: in Claude Code run /autodev-plan" in capsys.readouterr().out


def test_init_both_prefers_claude(monkeypatch, tmp_path) -> None:
    install(monkeypatch, claude=True, copilot=True)
    assert init_escalator(tmp_path) == "claude", "Claude stays the default when both exist"


def test_init_copilot_only(monkeypatch, tmp_path, capsys) -> None:
    install(monkeypatch, claude=False, copilot=True)
    assert init_escalator(tmp_path) == "copilot", "with only Copilot, plain init picks copilot"
    out = capsys.readouterr().out
    assert "Claude Code CLI not found, GitHub Copilot CLI found: escalating to Copilot" in out, out
    assert "Next: in Copilot (the `copilot` CLI or VS Code Copilot Chat) run /autodev-plan" in out
    assert not (tmp_path / ".github").exists(), "plain init still writes no .github files"


def test_init_neither_keeps_claude(monkeypatch, tmp_path) -> None:
    install(monkeypatch, claude=False, copilot=False)
    assert init_escalator(tmp_path) == "claude"


def test_init_copilot_flag_still_forces_copilot(monkeypatch, tmp_path) -> None:
    install(monkeypatch, claude=True, copilot=False)
    assert init_escalator(tmp_path, "--copilot") == "copilot"


def test_plain_init_leaves_existing_config(monkeypatch, tmp_path) -> None:
    install(monkeypatch, claude=False, copilot=True)
    ad = tmp_path / ".autodev"
    ad.mkdir()
    (ad / "config.json").write_text('{"escalator": "claude"}', encoding="utf-8")
    assert init_escalator(tmp_path) == "claude", "plain init never changes an existing config"


def test_plain_init_tolerates_broken_config(monkeypatch, tmp_path) -> None:
    install(monkeypatch, claude=True, copilot=True)
    ad = tmp_path / ".autodev"
    ad.mkdir()
    (ad / "config.json").write_text("{not json", encoding="utf-8")
    assert cli.main(["-C", str(tmp_path), "init"]) == 0
    assert (ad / "config.json").read_text(encoding="utf-8") == "{not json"


# autodev run explains a missing escalator ---------------------------------


@pytest.fixture()
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A one-task project; `cli.run` is replaced and its calls go to project.runs."""
    ad = tmp_path / ".autodev"
    ad.mkdir()
    task = {"id": "T1", "title": "t", "instructions": "x", "files": ["a.py"], "verify": "true"}
    (ad / "tasks.json").write_text(json.dumps({"project": "p", "tasks": [task]}), encoding="utf-8")
    runs.clear()
    monkeypatch.setattr(cli, "run", lambda *a: runs.append(a) or RunState())
    return tmp_path


def run_out(project: Path, capsys, escalator: str, *flags: str) -> tuple[int, str]:
    (project / ".autodev" / "config.json").write_text(
        json.dumps({"escalator": escalator}), encoding="utf-8"
    )
    code = cli.main(["-C", str(project), "run", *flags])
    return code, capsys.readouterr().out


def test_run_claude_missing_copilot_installed(monkeypatch, project, capsys) -> None:
    install(monkeypatch, claude=False, copilot=True)
    code, out = run_out(project, capsys, "claude")
    assert code == 1
    assert f"autodev: {CLAUDE_MISSING}" in out, out
    assert (
        "The GitHub Copilot CLI is installed: run `autodev run --escalator copilot`, "
        "or `autodev init --copilot` to switch this project."
    ) in out, out
    assert NO_ESCALATE in out, out
    assert runs == [], "the run must not start"


def test_run_copilot_missing_claude_installed(monkeypatch, project, capsys) -> None:
    install(monkeypatch, claude=True, copilot=False)
    code, out = run_out(project, capsys, "copilot")
    assert code == 1
    assert f"autodev: {COPILOT_MISSING}" in out, out
    assert (
        "The Claude Code CLI is installed: run `autodev run --escalator claude`, "
        'or set "escalator": "claude" in .autodev/config.json to switch this project.'
    ) in out, out
    assert NO_ESCALATE in out, out


def test_run_flag_names_the_missing_tool(monkeypatch, project, capsys) -> None:
    install(monkeypatch, claude=True, copilot=False)
    code, out = run_out(project, capsys, "claude", "--escalator", "copilot")
    assert code == 1
    assert f"autodev: {COPILOT_MISSING}" in out, "hint must follow --escalator, not the config"
    assert "The Claude Code CLI is installed" in out, out


def test_run_neither_installed(monkeypatch, project, capsys) -> None:
    install(monkeypatch, claude=False, copilot=False)
    code, out = run_out(project, capsys, "claude")
    assert code == 1
    assert "is installed" not in out, f"no switch suggestion when neither CLI exists:\n{out}"
    assert NO_ESCALATE in out, out


def test_run_no_escalate_works_without_either(monkeypatch, project, capsys) -> None:
    install(monkeypatch, claude=False, copilot=False)
    code, _ = run_out(project, capsys, "claude", "--no-escalate")
    assert code == 0, "--no-escalate needs neither CLI"
    assert len(runs) == 1
