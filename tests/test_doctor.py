"""`autodev doctor` and the model check at the end of setup (REQ-016 of SPEC.md)."""

from __future__ import annotations

import urllib.error

import pytest

from autodev import cli, install, ollama_setup
from autodev.ollama_setup import MODEL_NAME, SetupError

HEALTHY = {"tok_s": 110.0, "gpu_share": 1.0, "context": 49152, "others": []}


@pytest.fixture()
def fakes(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(ollama_setup, "gpu_info", lambda: seen.append("gpu") or "GPU: Fake 12 GB")
    monkeypatch.setattr(
        ollama_setup, "check_model", lambda *a, **k: seen.append("model") or dict(HEALTHY)
    )
    monkeypatch.setattr(install, "check_escalators", lambda: seen.append("cli") or {})
    return seen


# autodev doctor --------------------------------------------------------


def test_doctor_reports_everything(fakes: list[str], capsys: pytest.CaptureFixture) -> None:
    assert cli.main(["doctor"]) == 0, "a healthy machine makes `autodev doctor` return 0"
    out = capsys.readouterr().out
    assert fakes == ["gpu", "model", "cli"], (
        "doctor must call ollama_setup.gpu_info(), ollama_setup.check_model(), then "
        f"install.check_escalators(); got {fakes}"
    )
    assert "GPU: Fake 12 GB" in out, out
    assert f"{MODEL_NAME}: 110 tokens/s, 100% on GPU, context 49152" in out, (
        f"doctor must print the lines of ollama_setup.report_model():\n{out}"
    )


def test_doctor_runs_outside_a_project(fakes: list[str], tmp_path) -> None:
    assert cli.main(["-C", str(tmp_path), "doctor"]) == 0, "doctor needs no .autodev/ folder"


def test_doctor_ollama_unreachable(
    fakes: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    def down(*a, **k):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(ollama_setup, "check_model", down)
    assert cli.main(["doctor"]) == 1, "doctor returns 1 when the model check fails"
    out = capsys.readouterr().out
    assert "autodev: model check failed: <urlopen error connection refused>" in out, out
    assert "cli" in fakes, "doctor still checks the escalator CLIs after a failed model check"


def test_doctor_model_not_loaded(
    fakes: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    def missing(*a, **k):
        raise SetupError("qwen3.5:9b-fast is not loaded after a test run; check `ollama ps`")

    monkeypatch.setattr(ollama_setup, "check_model", missing)
    assert cli.main(["doctor"]) == 1
    assert "autodev: model check failed: qwen3.5:9b-fast is not loaded" in capsys.readouterr().out


# setup_ollama ends with the model check ---------------------------------


@pytest.fixture()
def setup_fakes(monkeypatch: pytest.MonkeyPatch, tmp_path) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(ollama_setup.sys, "platform", "win32")
    monkeypatch.setattr(ollama_setup, "_set_user_environment", lambda: None)
    monkeypatch.setattr(ollama_setup, "_find_ollama", lambda: "C:/fake/ollama.exe")
    monkeypatch.setattr(ollama_setup, "_start_server", lambda exe: None)
    monkeypatch.setattr(
        ollama_setup, "_ollama_command", lambda exe, *args: seen.append(" ".join(args[:2]))
    )
    monkeypatch.setattr(ollama_setup, "configure_opencode", lambda *a: seen.append("opencode"))
    monkeypatch.setattr(ollama_setup.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(ollama_setup, "gpu_info", lambda: seen.append("gpu") or "GPU: Fake")
    monkeypatch.setattr(
        ollama_setup, "check_model", lambda *a, **k: seen.append("model") or dict(HEALTHY)
    )
    return seen


def test_setup_ollama_checks_model_last(
    setup_fakes: list[str], capsys: pytest.CaptureFixture
) -> None:
    ollama_setup.setup_ollama()
    assert setup_fakes == ["pull qwen3.5:9b", f"create {MODEL_NAME}", "opencode", "gpu", "model"], (
        f"setup_ollama must pull, create, configure OpenCode, then gpu_info() and check_model(): "
        f"{setup_fakes}"
    )
    out = capsys.readouterr().out
    assert "GPU: Fake" in out and f"{MODEL_NAME}: 110 tokens/s" in out, out


def test_setup_ollama_model_check_failure_is_a_warning(
    setup_fakes: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    def down(*a, **k):
        raise urllib.error.URLError("timed out")

    monkeypatch.setattr(ollama_setup, "check_model", down)
    ollama_setup.setup_ollama()  # must not raise
    out = capsys.readouterr().out
    assert (
        "warning: could not measure the model speed: <urlopen error timed out>; "
        "run `autodev doctor` later"
    ) in out, out
