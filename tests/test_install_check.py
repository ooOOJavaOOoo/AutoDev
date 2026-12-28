"""autodev.install.check_escalators (REQ-007 of SPEC.md)."""

from __future__ import annotations

import pytest

from autodev import agents, install

MISSING_CLAUDE = (
    "missing claude: install Claude Code (https://claude.ai/download) or set AUTODEV_CLAUDE"
)
MISSING_COPILOT = (
    "missing copilot: install it with 'winget install GitHub.Copilot' or "
    "'npm install -g @github/copilot', run 'copilot login', or set AUTODEV_COPILOT"
)
NONE_FOUND = "no escalator found; autodev run --no-escalate still works"


def found(path: str):
    return lambda: path


def missing(msg: str):
    def lookup() -> str:
        raise FileNotFoundError(msg)

    return lookup


def test_both_found(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setattr(agents, "find_claude", found("C:/x/claude.exe"))
    monkeypatch.setattr(agents, "find_copilot", found("C:/x/copilot.exe"))
    result = install.check_escalators()
    out = capsys.readouterr().out
    assert result == {"claude": "C:/x/claude.exe", "copilot": "C:/x/copilot.exe"}, result
    assert "found claude: C:/x/claude.exe" in out, out
    assert "found copilot: C:/x/copilot.exe" in out, out
    assert "missing" not in out and NONE_FOUND not in out, out


def test_copilot_missing(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setattr(agents, "find_claude", found("C:/x/claude.exe"))
    monkeypatch.setattr(agents, "find_copilot", missing("not found"))
    result = install.check_escalators()
    out = capsys.readouterr().out
    assert result == {"claude": "C:/x/claude.exe", "copilot": None}, (
        f"a missing CLI must map to None: {result}"
    )
    assert MISSING_COPILOT in out, f"expected this exact line:\n{MISSING_COPILOT}\ngot:\n{out}"
    assert NONE_FOUND not in out, "claude was found, so do not print the 'no escalator' line"


def test_both_missing(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setattr(agents, "find_claude", missing("not found"))
    monkeypatch.setattr(agents, "find_copilot", missing("not found"))
    result = install.check_escalators()
    lines = capsys.readouterr().out.splitlines()
    assert result == {"claude": None, "copilot": None}, result
    assert lines == [MISSING_CLAUDE, MISSING_COPILOT, NONE_FOUND], (
        f"expected exactly these three lines in order, got {lines}"
    )
