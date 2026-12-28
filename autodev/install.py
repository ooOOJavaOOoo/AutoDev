"""Install files and manage folders for autodev."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from autodev import agents


SKILL_FRONTMATTER: str = (
    "---\n"
    "name: autodev-plan\n"
    "description: Turn a product idea or PRD into an autodev plan (SPEC.md, tasks.json, failing tests) that a small local model can execute unattended\n"
    "disable-model-invocation: true\n"
    "---\n"
)
SKILL_INPUT: str = (
    "Input: the text the user typed after `/autodev-plan` (a product idea, or a path to a PRD). If there is none, ask the user what to build."
)

TEMPLATES = Path(__file__).resolve().parent / "templates"


def skill_text() -> str:
    """Generate the Copilot skill text from the template."""
    text = (TEMPLATES / "copilot-autodev-plan.prompt.md").read_text(encoding="utf-8-sig")
    text = text.replace("\r\n", "\n")
    body = text.split("\n---\n", 1)[1]
    body = body.replace("Input: ${input:idea:Product idea, or path to a PRD}", SKILL_INPUT)
    return SKILL_FRONTMATTER + body


def install_planning_commands() -> list[tuple[str, Path]]:
    """Install planning-related files and prompts."""
    result: list[tuple[str, Path]] = []

    # (1) Claude command file
    dest = claude_commands_dir() / "autodev-plan.md"
    status = install_file(TEMPLATES / "claude-autodev-plan.md", dest)
    result.append((status, dest))
    print(f"{status}: {dest}")

    # (2) Copilot skill file
    dest = copilot_skills_dir() / "autodev-plan" / "SKILL.md"
    status = write_if_changed(skill_text().encode("utf-8"), dest)
    result.append((status, dest))
    print(f"{status}: {dest}")

    # (3) VS Code prompts for each directory
    for d in vscode_prompt_dirs():
        dest = d / "autodev-plan.prompt.md"
        status = install_file(TEMPLATES / "copilot-autodev-plan.prompt.md", dest)
        result.append((status, dest))
        print(f"{status}: {dest}")

    return result


def claude_commands_dir() -> Path:
    """Get the Claude commands directory."""
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        return Path(os.environ["CLAUDE_CONFIG_DIR"]) / "commands"
    return Path.home() / ".claude" / "commands"


def copilot_skills_dir() -> Path:
    """Get the Copilot skills directory."""
    if os.environ.get("COPILOT_HOME"):
        return Path(os.environ["COPILOT_HOME"]) / "skills"
    return Path.home() / ".copilot" / "skills"


def vscode_prompt_dirs() -> list[Path]:
    """Get the VS Code prompts directories."""
    if os.environ.get("AUTODEV_VSCODE_USER"):
        return [Path(os.environ["AUTODEV_VSCODE_USER"]) / "prompts"]

    base: Path
    platform = sys.platform
    if platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")

    dirs = [base / "Code" / "User" / "prompts"]
    if (base / "Code - Insiders" / "User").is_dir():
        dirs.append(base / "Code - Insiders" / "User" / "prompts")
    return dirs


def write_if_changed(data: bytes, dest: Path) -> str:
    """Write data to destination if changed."""
    if dest.is_file() and dest.read_bytes() == data:
        return "up to date"
    existed = dest.exists()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return "updated" if existed else "created"


def install_file(src: Path, dest: Path) -> str:
    """Install a file from source to destination."""
    return write_if_changed(src.read_bytes(), dest)


def check_escalators() -> dict[str, str | None]:
    """Check for available CLI escalators (Claude and Copilot)."""
    result = {}

    # Check Claude
    try:
        path = agents.find_claude()
        print(f"found claude: {path}")
        result["claude"] = path
    except FileNotFoundError:
        print("missing claude: install Claude Code (https://claude.ai/download) or set AUTODEV_CLAUDE")
        result["claude"] = None

    # Check Copilot
    try:
        path = agents.find_copilot()
        print(f"found copilot: {path}")
        result["copilot"] = path
    except FileNotFoundError:
        print("missing copilot: install it with 'winget install GitHub.Copilot' or 'npm install -g @github/copilot', run 'copilot login', or set AUTODEV_COPILOT")
        result["copilot"] = None

    # If both are missing, print the final message
    if result["claude"] is None and result["copilot"] is None:
        print("no escalator found; autodev run --no-escalate still works")

    return result
