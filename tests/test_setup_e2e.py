"""End-to-end smoke test: setup for both chats, then a Copilot-planned project escalates to Copilot.

Everything goes through autodev.cli.main with temporary folders; no real CLI or home folder
is touched (Definition of usable, step 2).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from autodev import agents, cli, install
from autodev.cli import TEMPLATES, main


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    claude_cfg = tmp_path / "claude-config"
    vscode_user = tmp_path / "vscode" / "User"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_cfg))
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path / "copilot-home"))
    monkeypatch.setenv("AUTODEV_VSCODE_USER", str(vscode_user))
    monkeypatch.setenv("AUTODEV_CLAUDE", "C:/fake/claude.exe")
    monkeypatch.setenv("AUTODEV_COPILOT", "C:/fake/copilot.exe")
    monkeypatch.setenv("AUTODEV_OPENCODE", "C:/fake/opencode.exe")
    return {
        "claude": claude_cfg / "commands" / "autodev-plan.md",
        "copilot": vscode_user / "prompts" / "autodev-plan.prompt.md",
        "skill": tmp_path / "copilot-home" / "skills" / "autodev-plan" / "SKILL.md",
        "project": tmp_path / "proj",
    }


def test_setup_then_copilot_project(env: dict[str, Path], capsys: pytest.CaptureFixture) -> None:
    # 1. autodev setup --skip-ollama installs /autodev-plan for Claude and Copilot.
    assert main(["setup", "--skip-ollama"]) == 0, "autodev setup --skip-ollama must return 0"
    out = capsys.readouterr().out
    assert env["claude"].read_bytes() == (TEMPLATES / "claude-autodev-plan.md").read_bytes(), (
        f"Claude Code command not installed at {env['claude']}"
    )
    assert env["copilot"].read_bytes() == (
        TEMPLATES / "copilot-autodev-plan.prompt.md"
    ).read_bytes(), f"Copilot Chat prompt not installed at {env['copilot']}"
    assert env["skill"].read_text(encoding="utf-8") == install.skill_text(), (
        f"Copilot skill not installed at {env['skill']}"
    )
    assert f"created: {env['skill']}" in out, out
    assert f"created: {env['claude']}" in out, out
    assert f"created: {env['copilot']}" in out, out
    assert "found claude: C:/fake/claude.exe" in out, out
    assert "found copilot: C:/fake/copilot.exe" in out, out

    # 2. Running it again changes nothing.
    assert main(["setup", "--skip-ollama"]) == 0
    out = capsys.readouterr().out
    assert f"up to date: {env['claude']}" in out, out
    assert f"up to date: {env['copilot']}" in out, out
    assert f"up to date: {env['skill']}" in out, out

    # 3. The Copilot prompt tells Copilot Chat to run `autodev init --copilot`.
    prompt = env["copilot"].read_text(encoding="utf-8")
    assert "autodev init --copilot" in prompt, "installed Copilot prompt must run init --copilot"

    # 4. A project initialised that way escalates to the Copilot CLI.
    project = env["project"]
    project.mkdir()
    assert main(["-C", str(project), "init"]) == 0  # a plain init first, as a user might
    assert main(["-C", str(project), "init", "--copilot"]) == 0
    cfg = cli.load_config(project)
    assert cfg["escalator"] == "copilot", f"init --copilot must set escalator copilot: {cfg}"
    assert cfg["copilot_max_credits"] == 0
    esc = cli.make_escalator(cfg)
    assert isinstance(esc, agents.CopilotAgent), f"expected CopilotAgent, got {type(esc)}"
    cmd = esc.build_cmd(project / "p.md")
    assert cmd[0] == "C:/fake/copilot.exe" and cmd[1] == "-p", cmd
    for flag in ("--silent", "--no-ask-user"):
        assert flag in cmd, f"the Copilot escalation command must include {flag}: {cmd}"
    skill = project / ".github" / "skills" / "autodev-plan" / "SKILL.md"
    assert skill.read_text(encoding="utf-8") == install.skill_text(), "project skill missing"
    saved = json.loads((project / ".autodev" / "config.json").read_text(encoding="utf-8"))
    assert saved["escalator"] == "copilot", saved
