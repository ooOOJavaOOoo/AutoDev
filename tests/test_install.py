"""autodev.install: planning-command folders and install_file (REQ-006 of SPEC.md)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from autodev import install


@pytest.fixture()
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CLAUDE_CONFIG_DIR", "AUTODEV_VSCODE_USER", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)


# claude_commands_dir ---------------------------------------------------


def test_claude_commands_dir_default(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(install.Path, "home", classmethod(lambda cls: tmp_path))
    assert install.claude_commands_dir() == tmp_path / ".claude" / "commands", (
        "without CLAUDE_CONFIG_DIR it must be Path.home() / '.claude' / 'commands'"
    )


def test_claude_commands_dir_honours_claude_config_dir(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    assert install.claude_commands_dir() == tmp_path / "cfg" / "commands", (
        "with CLAUDE_CONFIG_DIR set it must be Path(CLAUDE_CONFIG_DIR) / 'commands'"
    )


# vscode_prompt_dirs ----------------------------------------------------


def test_vscode_prompt_dirs_override(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AUTODEV_VSCODE_USER", str(tmp_path / "User"))
    assert install.vscode_prompt_dirs() == [tmp_path / "User" / "prompts"], (
        "AUTODEV_VSCODE_USER must give exactly [Path(AUTODEV_VSCODE_USER) / 'prompts']"
    )


def test_vscode_prompt_dirs_windows(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert install.vscode_prompt_dirs() == [tmp_path / "Code" / "User" / "prompts"], (
        "on win32 it must be [Path(APPDATA) / 'Code' / 'User' / 'prompts']"
    )


def test_vscode_prompt_dirs_adds_insiders_when_present(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    (tmp_path / "Code - Insiders" / "User").mkdir(parents=True)
    assert install.vscode_prompt_dirs() == [
        tmp_path / "Code" / "User" / "prompts",
        tmp_path / "Code - Insiders" / "User" / "prompts",
    ], "when 'Code - Insiders/User' exists, its prompts folder comes second"


def test_vscode_prompt_dirs_linux_xdg(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert install.vscode_prompt_dirs() == [tmp_path / "xdg" / "Code" / "User" / "prompts"], (
        "on linux it must be [Path(XDG_CONFIG_HOME) / 'Code' / 'User' / 'prompts']"
    )


def test_vscode_prompt_dirs_macos(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(install.Path, "home", classmethod(lambda cls: tmp_path))
    want = tmp_path / "Library" / "Application Support" / "Code" / "User" / "prompts"
    assert install.vscode_prompt_dirs() == [want], f"on darwin it must be [{want}]"


# install_file ----------------------------------------------------------


def test_install_file_created_updated_up_to_date(tmp_path: Path) -> None:
    src = tmp_path / "src.md"
    src.write_bytes(b"v1\n")
    dest = tmp_path / "deep" / "folder" / "dest.md"

    assert install.install_file(src, dest) == "created", "new file must return 'created'"
    assert dest.read_bytes() == b"v1\n", "dest must hold the same bytes as src"

    assert install.install_file(src, dest) == "up to date", "same bytes must return 'up to date'"

    src.write_bytes(b"v2\n")
    assert install.install_file(src, dest) == "updated", "different bytes must return 'updated'"
    assert dest.read_bytes() == b"v2\n"


def test_install_file_up_to_date_does_not_write(tmp_path: Path) -> None:
    src = tmp_path / "src.md"
    src.write_bytes(b"same")
    dest = tmp_path / "dest.md"
    dest.write_bytes(b"same")
    before = dest.stat().st_mtime_ns
    assert install.install_file(src, dest) == "up to date"
    assert dest.stat().st_mtime_ns == before, "an up-to-date file must not be rewritten"


# install_planning_commands ---------------------------------------------


def test_install_planning_commands(
    clean_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture,
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("AUTODEV_VSCODE_USER", str(tmp_path / "User"))
    claude_dest = tmp_path / "claude" / "commands" / "autodev-plan.md"
    copilot_dest = tmp_path / "User" / "prompts" / "autodev-plan.prompt.md"

    result = install.install_planning_commands()

    assert result == [("created", claude_dest), ("created", copilot_dest)], (
        f"expected [('created', {claude_dest}), ('created', {copilot_dest})], got {result}"
    )
    assert claude_dest.read_bytes() == (install.TEMPLATES / "claude-autodev-plan.md").read_bytes()
    assert copilot_dest.read_bytes() == (
        install.TEMPLATES / "copilot-autodev-plan.prompt.md"
    ).read_bytes()
    out = capsys.readouterr().out
    assert f"created: {claude_dest}" in out, f"expected 'created: <path>' lines:\n{out}"
    assert f"created: {copilot_dest}" in out, f"expected 'created: <path>' lines:\n{out}"

    again = install.install_planning_commands()
    assert [s for s, _ in again] == ["up to date", "up to date"], f"second run: {again}"


def test_templates_points_at_package_templates() -> None:
    assert install.TEMPLATES == Path(install.__file__).resolve().parent / "templates"
