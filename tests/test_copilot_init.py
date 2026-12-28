"""`autodev init --copilot` (REQ-009)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from autodev.cli import TEMPLATES, main

PROMPT = Path(".github") / "prompts" / "autodev-plan.prompt.md"


def test_init_copilot_installs_prompt_and_config(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    assert main(["-C", str(tmp_path), "init", "--copilot"]) == 0
    out = capsys.readouterr().out

    target = tmp_path / PROMPT
    assert target.is_file(), f"init --copilot must create {PROMPT}"
    expected = (TEMPLATES / "copilot-autodev-plan.prompt.md").read_text(encoding="utf-8")
    assert target.read_text(encoding="utf-8") == expected, "prompt must be a copy of the template"

    cfg = json.loads((tmp_path / ".autodev" / "config.json").read_text(encoding="utf-8"))
    assert cfg.get("escalator") == "copilot", f"new config.json must set escalator copilot: {cfg}"
    assert (tmp_path / ".autodev" / "tasks.json").is_file(), "normal init files still created"
    assert (tmp_path / ".autodev" / "SPEC.md").is_file()
    assert (
        "Next: in VS Code Copilot Chat run /autodev-plan to fill SPEC.md, tasks.json and the tests."
        in out
    ), f"wrong hint line:\n{out}"


def test_init_copilot_leaves_existing_files_alone(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    target = tmp_path / PROMPT
    target.parent.mkdir(parents=True)
    target.write_text("my own prompt", encoding="utf-8")
    ad = tmp_path / ".autodev"
    ad.mkdir()
    (ad / "config.json").write_text('{"escalator": "claude"}', encoding="utf-8")

    assert main(["-C", str(tmp_path), "init", "--copilot"]) == 0
    out = capsys.readouterr().out

    assert target.read_text(encoding="utf-8") == "my own prompt", "existing prompt overwritten"
    assert f"exists, left alone: {target}" in out, f"expected 'exists, left alone' line:\n{out}"


def test_init_copilot_sets_escalator_in_existing_config(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    ad = tmp_path / ".autodev"
    ad.mkdir()
    cfg_path = ad / "config.json"
    # A pre-patch config: no escalator key, a custom value, written with a BOM like PowerShell.
    cfg_path.write_text('{"max_escalations": 2, "claude_model": "opus"}', encoding="utf-8-sig")

    assert main(["-C", str(tmp_path), "init", "--copilot"]) == 0
    out = capsys.readouterr().out

    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    assert cfg == {"max_escalations": 2, "claude_model": "opus", "escalator": "copilot"}, (
        f"init --copilot must add escalator copilot and keep every other key: {cfg}"
    )
    assert f'set "escalator": "copilot" in {cfg_path}' in out, f"expected a 'set' line:\n{out}"


def test_init_copilot_switches_claude_and_is_idempotent(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    ad = tmp_path / ".autodev"
    ad.mkdir()
    cfg_path = ad / "config.json"
    cfg_path.write_text('{"escalator": "claude"}', encoding="utf-8")

    assert main(["-C", str(tmp_path), "init", "--copilot"]) == 0
    assert json.loads(cfg_path.read_text(encoding="utf-8")) == {"escalator": "copilot"}
    first = cfg_path.read_bytes()
    capsys.readouterr()

    assert main(["-C", str(tmp_path), "init", "--copilot"]) == 0
    out = capsys.readouterr().out
    assert cfg_path.read_bytes() == first, "a config already set to copilot must not be rewritten"
    assert "set \"escalator\"" not in out, f"nothing to set the second time:\n{out}"


def test_init_copilot_bad_config_fails_without_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    ad = tmp_path / ".autodev"
    ad.mkdir()
    cfg_path = ad / "config.json"
    cfg_path.write_text("{not json", encoding="utf-8")

    assert main(["-C", str(tmp_path), "init", "--copilot"]) == 1
    out = capsys.readouterr().out
    assert cfg_path.read_text(encoding="utf-8") == "{not json", "broken config must not be touched"
    assert f"autodev: cannot update {cfg_path}" in out, f"expected an error line:\n{out}"


def test_plain_init_never_modifies_existing_config(tmp_path: Path) -> None:
    ad = tmp_path / ".autodev"
    ad.mkdir()
    (ad / "config.json").write_text('{"escalator": "copilot"}', encoding="utf-8")
    assert main(["-C", str(tmp_path), "init"]) == 0
    assert (ad / "config.json").read_text(encoding="utf-8") == '{"escalator": "copilot"}'


def test_plain_init_has_no_copilot_files(
    tmp_path: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from autodev import agents

    monkeypatch.setattr(agents, "find_claude", lambda: "C:/fake/claude.exe")  # Claude installed
    assert main(["-C", str(tmp_path), "init"]) == 0
    out = capsys.readouterr().out
    assert not (tmp_path / ".github").exists(), "plain init must not create .github/"
    cfg = json.loads((tmp_path / ".autodev" / "config.json").read_text(encoding="utf-8"))
    assert cfg.get("escalator") == "claude", f"plain init config must set escalator claude: {cfg}"
    assert "Next: in Claude Code run /autodev-plan" in out, "plain init keeps the Claude hint"
