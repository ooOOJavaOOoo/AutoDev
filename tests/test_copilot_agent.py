"""CopilotAgent: GitHub Copilot CLI as the escalation agent (REQ-001, REQ-002 of SPEC.md)."""

from __future__ import annotations

from pathlib import Path

import pytest

from autodev import agents
from autodev.agents import AgentResult
from autodev.tasks import Task


def values_after(cmd: list[str], flag: str) -> list[str]:
    """Every value that directly follows `flag` in a command list."""
    return [cmd[i + 1] for i, part in enumerate(cmd[:-1]) if part == flag]


@pytest.fixture()
def fake_exe(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("AUTODEV_COPILOT", "C:/fake/copilot.exe")
    return "C:/fake/copilot.exe"


# REQ-001 ---------------------------------------------------------------


def test_find_copilot_prefers_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTODEV_COPILOT", "D:/tools/copilot.exe")
    monkeypatch.setattr(agents.shutil, "which", lambda name: "/should/not/be/used")
    assert agents.find_copilot() == "D:/tools/copilot.exe", (
        "find_copilot() must return AUTODEV_COPILOT when it is set"
    )


def test_find_copilot_falls_back_to_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTODEV_COPILOT", raising=False)
    seen: list[str] = []

    def which(name: str) -> str | None:
        seen.append(name)
        return "/usr/bin/copilot" if name == "copilot" else None

    monkeypatch.setattr(agents.shutil, "which", which)
    assert agents.find_copilot() == "/usr/bin/copilot", (
        "without AUTODEV_COPILOT, find_copilot() must return shutil.which('copilot')"
    )
    assert "copilot" in seen


def test_find_copilot_falls_back_to_localappdata(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("AUTODEV_COPILOT", raising=False)
    monkeypatch.setattr(agents.shutil, "which", lambda name: None)
    exe = tmp_path / "GitHubCopilotCLI" / "copilot.exe"
    exe.parent.mkdir()
    exe.write_text("", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert agents.find_copilot() == str(exe), (
        "when PATH has no copilot, find_copilot() must return "
        "str(Path(LOCALAPPDATA) / 'GitHubCopilotCLI' / 'copilot.exe') if that file exists"
    )


def test_find_copilot_raises_when_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("AUTODEV_COPILOT", raising=False)
    monkeypatch.setattr(agents.shutil, "which", lambda name: None)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))  # empty: no GitHubCopilotCLI folder
    with pytest.raises(FileNotFoundError) as exc:
        agents.find_copilot()
    assert str(exc.value) == "GitHub Copilot CLI not found; set AUTODEV_COPILOT"


# REQ-002 ---------------------------------------------------------------


def test_copilot_agent_defaults(fake_exe: str) -> None:
    agent = agents.CopilotAgent()
    assert agent.name == "copilot", "CopilotAgent.name must be 'copilot'"
    assert agent.exe == fake_exe, "CopilotAgent.exe must come from find_copilot()"
    assert agent.model == "", "default model must be '' (use Copilot's own default)"
    assert agent.max_credits == 0.0, "default max_credits must be 0.0 (no --max-ai-credits flag)"
    assert agent.shell_allow == agents.DEFAULT_SHELL_ALLOW, (
        "shell_allow must default to DEFAULT_SHELL_ALLOW"
    )


def test_build_cmd_exact_without_model(fake_exe: str, tmp_path: Path) -> None:
    agent = agents.CopilotAgent(shell_allow=["python", "pytest"])
    pf = tmp_path / "T9.copilot.md"
    cmd = agent.build_cmd(pf)
    expected = [
        fake_exe,
        "-p",
        f"Do the task described in the file {pf}. Follow its rules exactly.",
        "--no-color",
        "--silent",
        "--no-ask-user",
        "--allow-tool", "write",
        "--allow-tool", "shell(python:*)",
        "--allow-tool", "shell(pytest:*)",
        "--deny-tool", "shell(git:*)",
    ]  # fmt: skip
    assert cmd == expected, f"build_cmd returned\n{cmd}\nexpected\n{expected}"


def test_build_cmd_appends_model_when_set(fake_exe: str, tmp_path: Path) -> None:
    agent = agents.CopilotAgent(model="gpt-5", shell_allow=["python"])
    cmd = agent.build_cmd(tmp_path / "p.md")
    assert cmd[-2:] == ["--model", "gpt-5"], f"--model gpt-5 must be the last two items: {cmd}"
    assert values_after(cmd, "--model") == ["gpt-5"]


def test_build_cmd_never_allows_everything_or_git(fake_exe: str, tmp_path: Path) -> None:
    cmd = agents.CopilotAgent().build_cmd(tmp_path / "p.md")
    for flag in ("--allow-all-tools", "--allow-all", "--yolo"):
        assert flag not in cmd, f"never pass {flag}"
    assert "--max-ai-credits" not in cmd, "no --max-ai-credits flag when max_credits is 0"
    assert "--model" not in cmd, "no --model flag when model is ''"
    assert values_after(cmd, "--deny-tool") == ["shell(git:*)"]
    allowed = values_after(cmd, "--allow-tool")
    assert allowed == ["write"] + [f"shell({c}:*)" for c in agents.DEFAULT_SHELL_ALLOW], (
        f"--allow-tool values wrong: {allowed}"
    )


def test_build_cmd_adds_credit_cap_before_model(fake_exe: str, tmp_path: Path) -> None:
    agent = agents.CopilotAgent(model="gpt-5", shell_allow=["python"], max_credits=5)
    cmd = agent.build_cmd(tmp_path / "p.md")
    assert values_after(cmd, "--max-ai-credits") == ["5"], (
        f"max_credits=5 must add '--max-ai-credits', '5' (formatted with :g): {cmd}"
    )
    assert cmd[-4:] == ["--max-ai-credits", "5", "--model", "gpt-5"], (
        f"order must be ... --deny-tool shell(git:*) --max-ai-credits 5 --model gpt-5: {cmd}"
    )


def test_build_cmd_credit_cap_without_model(fake_exe: str, tmp_path: Path) -> None:
    agent = agents.CopilotAgent(shell_allow=["python"], max_credits=2.5)
    cmd = agent.build_cmd(tmp_path / "p.md")
    assert cmd[-2:] == ["--max-ai-credits", "2.5"], f"--max-ai-credits 2.5 must end the list: {cmd}"


# Escalation run ----------------------------------------------------------



def test_run_writes_prompt_and_calls_run_process(
    fake_exe: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict] = []

    def fake_run_process(cmd, cwd, timeout, stdin_text=None):
        calls.append({"cmd": cmd, "cwd": cwd, "timeout": timeout, "stdin": stdin_text})
        return AgentResult(0, "DONE: fixed it", cost_usd=0.0)

    monkeypatch.setattr(agents, "run_process", fake_run_process)
    task = Task(id="T7", title="t", instructions="do it", files=["a.py"], verify="true")
    agent = agents.CopilotAgent(shell_allow=["python"])

    res = agent.run(tmp_path, task, "PROMPT BODY", 123)

    prompt_file = tmp_path / ".autodev" / "state" / "prompts" / "T7.copilot.md"
    assert prompt_file.is_file(), f"prompt must be written to {prompt_file}"
    assert prompt_file.read_text(encoding="utf-8") == "PROMPT BODY"
    assert len(calls) == 1, "run() must call run_process exactly once"
    call = calls[0]
    assert call["cmd"] == agent.build_cmd(prompt_file), "run() must run build_cmd(prompt_file)"
    assert Path(call["cwd"]) == tmp_path, "run_process cwd must be the project root"
    assert call["timeout"] == 123
    assert call["stdin"] is None, "the prompt goes in a file, not stdin"
    assert isinstance(res, AgentResult)
    assert res.output == "DONE: fixed it"
    assert res.cost_usd == 0.0
