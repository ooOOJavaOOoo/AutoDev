"""autodev.install: the Copilot skill and install_planning_commands (REQ-007 of SPEC.md)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from autodev import install

PROMPT_INPUT = "Input: ${input:idea:Product idea, or path to a PRD}"
SKILL_FM = (
    "---\n"
    "name: autodev-plan\n"
    "description: Turn a product idea or PRD into an autodev plan (SPEC.md, tasks.json, "
    "failing tests) that a small local model can execute unattended\n"
    "disable-model-invocation: true\n"
    "---\n"
)
SKILL_IN = (
    "Input: the text the user typed after `/autodev-plan` (a product idea, or a path to a PRD). "
    "If there is none, ask the user what to build."
)


def prompt_body() -> str:
    text = (install.TEMPLATES / "copilot-autodev-plan.prompt.md").read_text(encoding="utf-8-sig")
    return text.replace("\r\n", "\n").split("\n---\n", 1)[1]


# skill_text ------------------------------------------------------------


def test_skill_constants() -> None:
    assert install.SKILL_FRONTMATTER == SKILL_FM, (
        f"SKILL_FRONTMATTER must be exactly:\n{SKILL_FM!r}\ngot:\n{install.SKILL_FRONTMATTER!r}"
    )
    assert install.SKILL_INPUT == SKILL_IN, f"SKILL_INPUT must be exactly:\n{SKILL_IN!r}"


def test_skill_text_is_prompt_body_with_skill_frontmatter() -> None:
    text = install.skill_text()
    assert text.startswith(SKILL_FM), f"skill_text() must start with SKILL_FRONTMATTER:\n{text[:300]}"
    want = SKILL_FM + prompt_body().replace(PROMPT_INPUT, SKILL_IN)
    assert text == want, (
        "skill_text() must be SKILL_FRONTMATTER + the prompt template body (everything after the "
        "first '\\n---\\n') with the ${input:...} line replaced by SKILL_INPUT"
    )


def test_skill_text_has_no_vscode_syntax_and_keeps_steps() -> None:
    text = install.skill_text()
    assert "${input:" not in text, "skills cannot use VS Code ${input:...} variables"
    assert SKILL_IN in text
    assert "\r\n" not in text, "skill_text() must use \\n line endings"
    steps = re.findall(r"^## Step \d+:.*$", prompt_body(), flags=re.M)
    assert len(steps) == 5 and all(s in text for s in steps), f"keep every step: {steps}"


# install_planning_commands ---------------------------------------------


@pytest.fixture()
def homes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Path]:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path / "copilot"))
    monkeypatch.setenv("AUTODEV_VSCODE_USER", str(tmp_path / "User"))
    return {
        "claude": tmp_path / "claude" / "commands" / "autodev-plan.md",
        "skill": tmp_path / "copilot" / "skills" / "autodev-plan" / "SKILL.md",
        "prompt": tmp_path / "User" / "prompts" / "autodev-plan.prompt.md",
    }


def test_install_planning_commands(homes: dict[str, Path], capsys: pytest.CaptureFixture) -> None:
    result = install.install_planning_commands()

    want = [("created", homes["claude"]), ("created", homes["skill"]), ("created", homes["prompt"])]
    assert result == want, f"expected (in this order) {want}\ngot {result}"
    assert homes["claude"].read_bytes() == (
        install.TEMPLATES / "claude-autodev-plan.md"
    ).read_bytes(), "Claude command must be a copy of templates/claude-autodev-plan.md"
    assert homes["skill"].read_bytes() == install.skill_text().encode("utf-8"), (
        "the Copilot skill must hold skill_text() encoded as UTF-8"
    )
    assert homes["prompt"].read_bytes() == (
        install.TEMPLATES / "copilot-autodev-plan.prompt.md"
    ).read_bytes(), "VS Code prompt must be a copy of templates/copilot-autodev-plan.prompt.md"
    out = capsys.readouterr().out
    for dest in homes.values():
        assert f"created: {dest}" in out, f"expected 'created: {dest}' in:\n{out}"


def test_install_planning_commands_second_run(homes: dict[str, Path]) -> None:
    install.install_planning_commands()
    again = install.install_planning_commands()
    assert [s for s, _ in again] == ["up to date"] * 3, f"second run: {again}"


def test_install_planning_commands_updates_stale_copy(homes: dict[str, Path]) -> None:
    homes["skill"].parent.mkdir(parents=True)
    homes["skill"].write_text("old skill", encoding="utf-8")
    result = dict((dest, status) for status, dest in install.install_planning_commands())
    assert result[homes["skill"]] == "updated", f"a stale skill must be 'updated': {result}"
    assert homes["skill"].read_text(encoding="utf-8") == install.skill_text()
