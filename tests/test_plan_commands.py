"""Packaged planning commands (REQ-004, REQ-005 of SPEC.md)."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "autodev" / "templates"
CLAUDE_SRC = REPO / "claude" / "commands" / "autodev-plan.md"
CLAUDE_TPL = TEMPLATES / "claude-autodev-plan.md"
COPILOT_TPL = TEMPLATES / "copilot-autodev-plan.prompt.md"


def read(p: Path) -> str:
    assert p.is_file(), f"missing file: {p}"
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def step(text: str, n: int) -> str:
    """The body of '## Step n:' up to the next '## ' heading."""
    m = re.search(rf"^## Step {n}:.*?(?=^## |\Z)", text, flags=re.M | re.S)
    assert m, f"no '## Step {n}:' section found"
    return m.group(0)


def item(section: str, n: int) -> str:
    """Numbered list item 'n.' of a section, as one line."""
    m = re.search(rf"^{n}\. .*$", section, flags=re.M)
    assert m, f"no numbered item '{n}.' in:\n{section}"
    return m.group(0)


# REQ-004 ---------------------------------------------------------------


def test_claude_template_is_a_copy_of_the_command() -> None:
    assert read(CLAUDE_TPL) == read(CLAUDE_SRC), (
        "autodev/templates/claude-autodev-plan.md must be an exact copy of "
        "claude/commands/autodev-plan.md"
    )


def test_claude_command_still_uses_plain_init() -> None:
    text = read(CLAUDE_SRC)
    assert "run `autodev init` first if `.autodev/` is missing" in text, (
        "claude/commands/autodev-plan.md must NOT be changed"
    )
    assert "autodev init --copilot" not in text, "the Claude command must not mention --copilot"


# REQ-005 ---------------------------------------------------------------


def test_copilot_step2_runs_init_copilot() -> None:
    s2 = step(read(COPILOT_TPL), 2)
    want = (
        "First run `autodev init --copilot` in the terminal, even if `.autodev/` exists: "
        "it keeps SPEC.md, tasks.json and your other settings, and sets "
        '`"escalator": "copilot"` so stuck tasks escalate to the GitHub Copilot CLI.'
    )
    assert want in s2, f"Step 2 of the Copilot prompt must contain:\n{want}\n---\ngot:\n{s2}"
    assert "run `autodev init` first if `.autodev/` is missing" not in s2, (
        "remove the old '(run `autodev init` first if `.autodev/` is missing)' text from Step 2"
    )


def test_copilot_step5_commits_the_prompt_file() -> None:
    commit = item(step(read(COPILOT_TPL), 5), 3)
    assert "`.github/prompts/autodev-plan.prompt.md`" in commit, (
        "Step 5 item 3 (the commit list) must also name "
        f"`.github/prompts/autodev-plan.prompt.md`:\n{commit}"
    )
    assert "`.github/skills/autodev-plan/SKILL.md`" in commit, (
        "Step 5 item 3 (the commit list) must also name "
        f"`.github/skills/autodev-plan/SKILL.md`:\n{commit}"
    )
    assert "`.autodev/tasks.json`" in commit, f"keep the existing commit list:\n{commit}"


def test_copilot_step5_hand_off() -> None:
    hand_off = item(step(read(COPILOT_TPL), 5), 4)
    tail = (
        " Stuck tasks escalate to the GitHub Copilot CLI. Do not run `autodev run` yourself: "
        "the user starts it in a terminal, and nobody edits files while it runs."
    )
    assert hand_off.endswith(tail), f"Step 5 item 4 must end with:\n{tail}\ngot:\n{hand_off}"
    assert "`autodev run`" in hand_off, f"keep the start command:\n{hand_off}"


def test_copilot_prompt_keeps_its_frontmatter_and_input() -> None:
    text = read(COPILOT_TPL)
    assert text.startswith("---\nname: autodev-plan\n"), "keep the frontmatter name line"
    assert "agent: agent" in text.split("\n---", 1)[0], "keep 'agent: agent' in the frontmatter"
    assert "Input: ${input:idea:Product idea, or path to a PRD}" in text
