"""Config keys, make_escalator() and `autodev run --escalator` (REQ-004, REQ-005, REQ-006)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from autodev import agents, cli
from autodev.tasks import RunState


@pytest.fixture()
def fake_exes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTODEV_COPILOT", "C:/fake/copilot.exe")
    monkeypatch.setenv("AUTODEV_CLAUDE", "C:/fake/claude.exe")
    monkeypatch.setenv("AUTODEV_OPENCODE", "C:/fake/opencode.exe")


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    ad = tmp_path / ".autodev"
    ad.mkdir()
    task = {"id": "T1", "title": "t", "instructions": "x", "files": ["a.py"], "verify": "true"}
    (ad / "tasks.json").write_text(json.dumps({"project": "p", "tasks": [task]}), encoding="utf-8")
    return tmp_path


# REQ-004 ---------------------------------------------------------------


def test_default_config_has_escalator_keys() -> None:
    assert cli.DEFAULT_CONFIG.get("escalator") == "claude", "default escalator must be 'claude'"
    assert cli.DEFAULT_CONFIG.get("copilot_model") == "", "default copilot_model must be ''"


def test_load_config_fills_escalator_defaults(project: Path) -> None:
    (project / ".autodev" / "config.json").write_text('{"max_escalations": 2}', encoding="utf-8")
    cfg = cli.load_config(project)
    assert cfg["escalator"] == "claude"
    assert cfg["copilot_model"] == ""
    assert cfg["max_escalations"] == 2


# REQ-005 ---------------------------------------------------------------


def test_make_escalator_copilot_from_config(fake_exes: None) -> None:
    cfg = dict(cli.DEFAULT_CONFIG, escalator="copilot", copilot_model="gpt-5", shell_allow=["py"])
    esc = cli.make_escalator(cfg)
    assert isinstance(esc, agents.CopilotAgent), f"expected CopilotAgent, got {type(esc)}"
    assert esc.model == "gpt-5", "copilot model must come from cfg['copilot_model']"
    assert esc.shell_allow == ["py"], "shell_allow must come from cfg['shell_allow']"


def test_make_escalator_claude_from_config(fake_exes: None) -> None:
    cfg = dict(cli.DEFAULT_CONFIG, claude_model="opus", claude_budget_usd="2.5")
    esc = cli.make_escalator(cfg)
    assert isinstance(esc, agents.ClaudeAgent), f"expected ClaudeAgent, got {type(esc)}"
    assert esc.model == "opus"
    assert esc.budget_usd == 2.5, "budget must be float(cfg['claude_budget_usd'])"
    assert esc.shell_allow == cfg["shell_allow"]


def test_make_escalator_name_overrides_config(fake_exes: None) -> None:
    cfg = dict(cli.DEFAULT_CONFIG, escalator="claude")
    assert isinstance(cli.make_escalator(cfg, "copilot"), agents.CopilotAgent)
    cfg = dict(cli.DEFAULT_CONFIG, escalator="copilot")
    assert isinstance(cli.make_escalator(cfg, "claude"), agents.ClaudeAgent)


def test_make_escalator_rejects_unknown(fake_exes: None) -> None:
    with pytest.raises(ValueError) as exc:
        cli.make_escalator(dict(cli.DEFAULT_CONFIG), "gemini")
    assert str(exc.value) == "unknown escalator 'gemini'; use 'claude' or 'copilot'"


# REQ-006 ---------------------------------------------------------------


def capture_run(monkeypatch: pytest.MonkeyPatch) -> list:
    seen: list = []

    def fake_run(root, spec, local, escalator, opts):
        seen.append(escalator)
        return RunState()

    monkeypatch.setattr(cli, "run", fake_run)
    return seen


def test_run_flag_selects_copilot(
    fake_exes: None, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".autodev" / "config.json").write_text(
        '{"copilot_model": "gpt-5"}', encoding="utf-8"
    )
    seen = capture_run(monkeypatch)
    assert cli.main(["-C", str(project), "run", "--escalator", "copilot"]) == 0
    assert len(seen) == 1, "run() must be called once"
    assert isinstance(seen[0], agents.CopilotAgent), f"escalator was {type(seen[0])}"
    assert seen[0].model == "gpt-5"


def test_run_uses_config_escalator(
    fake_exes: None, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".autodev" / "config.json").write_text(
        '{"escalator": "copilot"}', encoding="utf-8"
    )
    seen = capture_run(monkeypatch)
    assert cli.main(["-C", str(project), "run"]) == 0
    assert isinstance(seen[0], agents.CopilotAgent), "config escalator 'copilot' was ignored"


def test_run_default_is_still_claude(
    fake_exes: None, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = capture_run(monkeypatch)
    assert cli.main(["-C", str(project), "run"]) == 0
    assert isinstance(seen[0], agents.ClaudeAgent), "default escalator must stay Claude"


def test_run_no_escalate_passes_none(
    fake_exes: None, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = capture_run(monkeypatch)
    assert cli.main(["-C", str(project), "run", "--no-escalate", "--escalator", "copilot"]) == 0
    assert seen == [None], "--no-escalate must pass escalator=None"


def test_run_unknown_escalator_exits_1(
    fake_exes: None, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    seen = capture_run(monkeypatch)
    assert cli.main(["-C", str(project), "run", "--escalator", "gemini"]) == 1
    out = capsys.readouterr().out
    assert "autodev: unknown escalator 'gemini'; use 'claude' or 'copilot'" in out, out
    assert seen == [], "run() must not start when the escalator is invalid"


def test_run_missing_copilot_exits_1(
    fake_exes: None, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.delenv("AUTODEV_COPILOT")
    monkeypatch.setattr(agents.shutil, "which", lambda name: None)
    monkeypatch.setenv("LOCALAPPDATA", str(project))  # no GitHubCopilotCLI folder here
    seen = capture_run(monkeypatch)
    assert cli.main(["-C", str(project), "run", "--escalator", "copilot"]) == 1
    out = capsys.readouterr().out
    assert "autodev: GitHub Copilot CLI not found; set AUTODEV_COPILOT" in out, out
    assert seen == [], "run() must not start when the Copilot CLI is missing"


# copilot_max_credits (REQ-003 of SPEC.md) --------------------------------


def test_default_config_has_copilot_max_credits() -> None:
    assert cli.DEFAULT_CONFIG.get("copilot_max_credits") == 0, (
        "DEFAULT_CONFIG must have 'copilot_max_credits': 0"
    )


def test_make_escalator_passes_copilot_max_credits(fake_exes: None) -> None:
    cfg = dict(cli.DEFAULT_CONFIG, escalator="copilot", copilot_max_credits="3")
    esc = cli.make_escalator(cfg)
    assert isinstance(esc, agents.CopilotAgent), f"expected CopilotAgent, got {type(esc)}"
    assert esc.max_credits == 3.0, (
        "max_credits must be float(cfg['copilot_max_credits']), "
        f"got {getattr(esc, 'max_credits', None)!r}"
    )


def test_make_escalator_copilot_default_has_no_cap(fake_exes: None) -> None:
    esc = cli.make_escalator(dict(cli.DEFAULT_CONFIG), "copilot")
    assert esc.max_credits == 0.0, "default config must give max_credits 0.0"
