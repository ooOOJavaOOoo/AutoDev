"""README and setup-agent-instructions describe setup for both chats (REQ-009 of SPEC.md)."""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
README = REPO / "README.md"
AGENT = REPO / "setup-agent-instructions.md"


def section(text: str, heading: str) -> str:
    start = text.find(heading)
    assert start >= 0, f"README.md needs a '{heading}' section"
    nxt = text.find("\n## ", start + len(heading))
    nxt3 = text.find("\n### ", start + len(heading))
    ends = [e for e in (nxt, nxt3) if e > 0]
    return text[start : min(ends) if ends else len(text)]


def test_readme_manual_setup_covers_both_chats() -> None:
    body = section(README.read_text(encoding="utf-8"), "### Manual setup")
    for needle in (
        "autodev setup --skip-ollama",
        "Claude Code",
        "Copilot Chat",
        "/autodev-plan",
        "~/.copilot/skills",
        "autodev doctor",
        "100-115 tokens/s",
    ):
        assert needle in body, f"the '### Manual setup' section must mention {needle!r}"
    assert "copy `claude/commands/autodev-plan.md`" not in body, (
        "remove the manual 'copy `claude/commands/autodev-plan.md`' step; autodev setup does it"
    )


def test_readme_config_and_copilot_section() -> None:
    text = README.read_text(encoding="utf-8")
    assert "| `copilot_max_credits` |" in text, (
        "config table needs a row starting '| `copilot_max_credits` |'"
    )
    body = section(text, "## GitHub Copilot mode")
    for needle in (
        "copilot_max_credits",
        "winget install GitHub.Copilot",
        ".autodev/state/prompts/<task>.copilot.out.txt",
    ):
        assert needle in body, f"the '## GitHub Copilot mode' section must mention {needle!r}"


def test_setup_agent_installs_copilot_cli() -> None:
    text = AGENT.read_text(encoding="utf-8")
    for needle in (
        "copilot --version",
        "winget install GitHub.Copilot",
        "npm install -g @github/copilot",
        "copilot login",
        "autodev doctor",
    ):
        assert needle in text, f"setup-agent-instructions.md must mention {needle!r}"


def test_setup_agent_no_manual_command_download() -> None:
    text = AGENT.read_text(encoding="utf-8")
    assert "raw.githubusercontent.com" not in text, (
        "remove the manual planning-command download; `autodev setup` installs it"
    )
    assert "autodev setup" in text
