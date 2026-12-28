"""Run the local agent (OpenCode + Ollama) or the escalation agent (Claude Code, headless)."""

from __future__ import annotations

import glob
import json
import os
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from autodev.tasks import STATE_DIR, Task


@dataclass
class AgentResult:
    exit_code: int
    output: str
    timed_out: bool = False
    cost_usd: float = 0.0


class Agent(Protocol):
    name: str

    def run(self, root: Path, task: Task, prompt: str, timeout: int) -> AgentResult: ...


def run_process(
    cmd: list[str], cwd: Path, timeout: int, stdin_text: str | None = None
) -> AgentResult:
    """Run a command, killing the whole process tree on timeout."""
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        **kwargs,
    )
    try:
        out, _ = proc.communicate(input=stdin_text, timeout=timeout)
        return AgentResult(proc.returncode, out or "")
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        out, _ = proc.communicate()
        return AgentResult(-1, out or "", timed_out=True)


def _kill_tree(proc: subprocess.Popen) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def find_opencode() -> str:
    """Prefer the real exe (no cmd.exe 8 KB argument limit)."""
    if env := os.environ.get("AUTODEV_OPENCODE"):
        return env
    if found := shutil.which("opencode-cli"):
        return found
    desktop = Path(os.environ.get("LOCALAPPDATA", "")) / (
        "Programs/ai.opencode.desktop/resources/opencode-cli.exe"
    )
    if desktop.is_file():
        return str(desktop)
    if found := shutil.which("opencode"):
        return found
    raise FileNotFoundError("OpenCode CLI not found; set AUTODEV_OPENCODE")


def find_claude() -> str:
    if env := os.environ.get("AUTODEV_CLAUDE"):
        return env
    if found := shutil.which("claude"):
        return found
    pattern = os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "Claude-Data", "*", "claude-code", "*", "*", "claude.exe"
    )
    candidates = sorted(glob.glob(pattern), key=os.path.getmtime, reverse=True)
    if candidates:
        return candidates[0]
    raise FileNotFoundError("Claude Code CLI not found; set AUTODEV_CLAUDE")


def find_copilot() -> str:
    if env := os.environ.get("AUTODEV_COPILOT"):
        return env
    if found := shutil.which("copilot"):
        return found
    exe = Path(os.environ.get("LOCALAPPDATA", "")) / "GitHubCopilotCLI" / "copilot.exe"
    if exe.is_file():
        return str(exe)
    raise FileNotFoundError("GitHub Copilot CLI not found; set AUTODEV_COPILOT")


def _write_prompt(root: Path, task: Task, prompt: str, who: str) -> Path:
    path = root / STATE_DIR / "prompts" / f"{task.id}.{who}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(prompt, encoding="utf-8")
    return path


class LocalAgent:
    """OpenCode headless run with the `autodev` agent on the local Ollama model."""

    name = "local"

    def __init__(self, model: str = "ollama/agent", agent: str = "autodev") -> None:
        self.exe = find_opencode()
        self.model = model
        self.agent = agent

    def run(self, root: Path, task: Task, prompt: str, timeout: int) -> AgentResult:
        prompt_file = _write_prompt(root, task, prompt, "local")
        cmd = [
            self.exe, "run",
            "--standalone", "--auto", "--archived",
            "--agent", self.agent,
            "--model", self.model,
            "--title", f"autodev {task.id}",
            "--file", str(prompt_file),
            "Do the task described in the attached file. Follow its rules exactly.",
        ]  # fmt: skip
        return run_process(cmd, root, timeout)


DEFAULT_SHELL_ALLOW = ["python", "py", "pytest", "ruff", "mypy", "uv", "pip", "node", "npm", "npx"]


class ClaudeAgent:
    """Claude Code in print mode, limited tools, hard per-call dollar cap."""

    name = "claude"

    def __init__(
        self,
        model: str = "sonnet",
        budget_usd: float = 1.0,
        shell_allow: list[str] | None = None,
    ) -> None:
        self.exe = find_claude()
        self.model = model
        self.budget_usd = budget_usd
        self.shell_allow = shell_allow or DEFAULT_SHELL_ALLOW

    def run(self, root: Path, task: Task, prompt: str, timeout: int) -> AgentResult:
        _write_prompt(root, task, prompt, "claude")
        allowed = ["Read", "Edit", "Write", "Glob", "Grep"]
        allowed += [f"Bash({c} *)" for c in self.shell_allow]
        cmd = [
            self.exe, "-p",
            "--model", self.model,
            "--output-format", "json",
            "--permission-mode", "acceptEdits",
            "--max-budget-usd", f"{self.budget_usd:.2f}",
            "--no-session-persistence",
            "--allowedTools", *allowed,
            "--disallowedTools", "Bash(git *)", "WebFetch", "WebSearch",
        ]  # fmt: skip
        res = run_process(cmd, root, timeout, stdin_text=prompt)
        res.cost_usd, text = _parse_claude_json(res.output)
        if text:
            res.output = text
        return res


class CopilotAgent:
    """GitHub Copilot CLI as the escalation agent."""

    name = "copilot"

    def __init__(self, model: str = "", shell_allow: list[str] | None = None, max_credits: float = 0.0) -> None:
        self.exe = find_copilot()
        self.model = model
        self.shell_allow = shell_allow or DEFAULT_SHELL_ALLOW
        self.max_credits = max_credits

    def build_cmd(self, prompt_file: Path) -> list[str]:
        cmd = [
            self.exe, "-p",
            f"Do the task described in the file {prompt_file}. Follow its rules exactly.",
            "--no-color",
            "--silent",
            "--no-ask-user",
            "--allow-tool", "write",
        ]  # fmt: skip
        for c in self.shell_allow:
            cmd += ["--allow-tool", f"shell({c}:*)"]  # :* = any args/subcommand
        cmd += ["--deny-tool", "shell(git:*)"]  # bare shell(git) misses `git commit`
        if self.max_credits > 0:
            cmd += ["--max-ai-credits", f"{self.max_credits:g}"]
        if self.model:
            cmd += ["--model", self.model]
        return cmd

    def run(self, root: Path, task: Task, prompt: str, timeout: int) -> AgentResult:
        prompt_file = _write_prompt(root, task, prompt, "copilot")
        res = run_process(self.build_cmd(prompt_file), root, timeout)
        res.cost_usd = 0.0
        return res


def _parse_claude_json(raw: str) -> tuple[float, str]:
    start = raw.find("{")
    if start < 0:
        return 0.0, ""
    try:
        data = json.loads(raw[start:])
    except json.JSONDecodeError:
        return 0.0, ""
    return float(data.get("total_cost_usd") or 0.0), str(data.get("result") or "")
