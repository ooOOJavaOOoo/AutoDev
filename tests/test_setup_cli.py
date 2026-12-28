"""`autodev setup` installs the planning commands and checks CLIs first (REQ-008 of SPEC.md)."""

from __future__ import annotations

import pytest

from autodev import cli, install, ollama_setup


@pytest.fixture()
def calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record the order of the three setup steps without doing any real work."""
    seen: list[str] = []
    monkeypatch.setattr(install, "install_planning_commands", lambda: seen.append("install") or [])
    monkeypatch.setattr(install, "check_escalators", lambda: seen.append("check") or {})
    monkeypatch.setattr(ollama_setup, "setup_ollama", lambda: seen.append("ollama"))
    return seen


def test_setup_runs_install_then_check_then_ollama(calls: list[str]) -> None:
    assert cli.main(["setup"]) == 0
    assert calls == ["install", "check", "ollama"], (
        "cmd_setup must call install.install_planning_commands(), then "
        f"install.check_escalators(), then ollama_setup.setup_ollama(); got {calls}"
    )


def test_setup_skip_ollama(calls: list[str]) -> None:
    assert cli.main(["setup", "--skip-ollama"]) == 0
    assert calls == ["install", "check"], f"--skip-ollama must not call setup_ollama: {calls}"


def test_setup_ollama_failure_returns_1(
    calls: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    def boom() -> None:
        raise ollama_setup.SetupError("no ollama")

    monkeypatch.setattr(ollama_setup, "setup_ollama", boom)
    assert cli.main(["setup"]) == 1
    assert calls == ["install", "check"], "commands are installed even when Ollama fails"
    assert "setup failed: no ollama" in capsys.readouterr().err


def test_setup_install_oserror_returns_1(
    calls: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    def denied() -> list:
        raise PermissionError("access denied")

    monkeypatch.setattr(install, "install_planning_commands", denied)
    assert cli.main(["setup", "--skip-ollama"]) == 1
    err = capsys.readouterr().err
    assert "setup failed: access denied" in err, f"expected 'setup failed: access denied':\n{err}"
    assert calls == [], "stop before check_escalators when installing fails"


def test_setup_missing_clis_do_not_fail(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setattr(install, "install_planning_commands", lambda: [])
    monkeypatch.setattr(
        install, "check_escalators", lambda: {"claude": None, "copilot": None}
    )
    assert cli.main(["setup", "--skip-ollama"]) == 0, "missing CLIs are a warning, not a failure"
