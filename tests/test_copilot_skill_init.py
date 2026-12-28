"""`autodev init --copilot` writes the project Copilot skill (REQ-010 of SPEC.md)."""

from __future__ import annotations

from pathlib import Path

import pytest

from autodev import install
from autodev.cli import main

SKILL = Path(".github") / "skills" / "autodev-plan" / "SKILL.md"


def test_init_copilot_writes_project_skill(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    assert main(["-C", str(tmp_path), "init", "--copilot"]) == 0
    out = capsys.readouterr().out
    target = tmp_path / SKILL
    assert target.is_file(), f"init --copilot must create {SKILL}"
    assert target.read_text(encoding="utf-8") == install.skill_text(), (
        "the project skill must hold autodev.install.skill_text()"
    )
    assert f"created {target}" in out, f"expected 'created {target}' in:\n{out}"


def test_init_copilot_leaves_existing_skill(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    target = tmp_path / SKILL
    target.parent.mkdir(parents=True)
    target.write_text("my own skill", encoding="utf-8")
    assert main(["-C", str(tmp_path), "init", "--copilot"]) == 0
    out = capsys.readouterr().out
    assert target.read_text(encoding="utf-8") == "my own skill", "existing skill overwritten"
    assert f"exists, left alone: {target}" in out, f"expected 'exists, left alone' line:\n{out}"


def test_plain_init_writes_no_skill(tmp_path: Path) -> None:
    assert main(["-C", str(tmp_path), "init"]) == 0
    assert not (tmp_path / ".github").exists(), "plain init must not create .github/"
