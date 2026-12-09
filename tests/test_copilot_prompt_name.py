"""The Copilot prompt file is named /autodev-plan in its frontmatter (REQ-008)."""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
COPILOT = REPO / "autodev" / "templates" / "copilot-autodev-plan.prompt.md"
CLAUDE = REPO / "claude" / "commands" / "autodev-plan.md"


def frontmatter_lines(p: Path) -> list[str]:
    text = p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    assert text.startswith("---\n"), f"{p} must start with a '---' frontmatter line"
    end = text.find("\n---", 3)
    assert end > 0, f"{p} frontmatter must be closed by a second '---' line"
    return text[4:end].split("\n")


def test_copilot_prompt_has_name_autodev_plan() -> None:
    lines = frontmatter_lines(COPILOT)
    assert "name: autodev-plan" in lines, (
        f"copilot prompt frontmatter must contain 'name: autodev-plan', got: {lines}"
    )


def test_copilot_and_claude_prompts_share_the_name_line() -> None:
    copilot = [l for l in frontmatter_lines(COPILOT) if l.startswith("name:")]
    claude = [l for l in frontmatter_lines(CLAUDE) if l.startswith("name:")]
    assert copilot == claude, (
        f"name lines differ: copilot={copilot} claude={claude}"
    )
