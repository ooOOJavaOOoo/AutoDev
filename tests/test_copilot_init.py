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
    cfg = json.loads((ad / "config.json").read_text(encoding="utf-8"))
    assert cfg == {"escalator": "claude"}, "existing config.json must never be modified"


def test_plain_init_has_no_copilot_files(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    assert main(["-C", str(tmp_path), "init"]) == 0
    out = capsys.readouterr().out
    assert not (tmp_path / ".github").exists(), "plain init must not create .github/"
    cfg = json.loads((tmp_path / ".autodev" / "config.json").read_text(encoding="utf-8"))
    assert cfg.get("escalator") == "claude", f"plain init config must set escalator claude: {cfg}"
    assert "Next: in Claude Code run /autodev-plan" in out, "plain init keeps the Claude hint"
