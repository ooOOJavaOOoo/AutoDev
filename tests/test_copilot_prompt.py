"""The Copilot version of the planning command (REQ-008)."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
COPILOT = REPO / "autodev" / "templates" / "copilot-autodev-plan.prompt.md"
CLAUDE = REPO / "claude" / "commands" / "autodev-plan.md"


def read(p: Path) -> str:
    assert p.is_file(), f"missing file: {p}"
    return p.read_text(encoding="utf-8-sig")


def frontmatter(text: str) -> str:
    assert text.startswith("---\n") or text.startswith("---\r\n"), (
        "prompt file must start with a '---' frontmatter line"
    )
    end = text.find("\n---", 3)
    assert end > 0, "frontmatter must be closed by a second '---' line"
    return text[: end + 4]


def test_prompt_file_frontmatter() -> None:
    fm = frontmatter(read(COPILOT))
    assert "description:" in fm, f"frontmatter needs a description: line:\n{fm}"
    assert "agent: agent" in fm, f"frontmatter needs 'agent: agent':\n{fm}"


def test_prompt_file_uses_input_variable() -> None:
    text = read(COPILOT)
    assert "Input: ${input:idea:Product idea, or path to a PRD}" in text, (
        "the Input line must use the VS Code variable ${input:idea:Product idea, or path to a PRD}"
    )
    assert "$ARGUMENTS" not in text, "$ARGUMENTS is Claude Code syntax; remove it"


def test_prompt_file_keeps_every_step() -> None:
    steps = re.findall(r"^## Step \d+:.*$", read(CLAUDE), flags=re.M)
    assert steps, "claude/commands/autodev-plan.md should have '## Step N:' headings"
    text = read(COPILOT)
    missing = [s.strip() for s in steps if s.strip() not in text]
    assert not missing, f"these headings from the Claude command are missing: {missing}"


def test_prompt_file_keeps_key_rules() -> None:
    text = read(COPILOT)
    for needle in ("autodev plan-check --run-verify", "Definition of usable", "tasks.json"):
        assert needle in text, f"prompt file must still mention {needle!r}"
    assert len(text) > 0.8 * len(read(CLAUDE)), (
        "prompt file is much shorter than the Claude command; copy the whole body"
    )
