"""README documents GitHub Copilot mode (REQ-010)."""

from __future__ import annotations

from pathlib import Path

README = Path(__file__).resolve().parents[1] / "README.md"


def section(text: str, heading: str) -> str:
    start = text.find(heading)
    assert start >= 0, f"README.md needs a '{heading}' section"
    nxt = text.find("\n## ", start + len(heading))
    return text[start : nxt if nxt > 0 else len(text)]


def test_readme_has_copilot_section() -> None:
    body = section(README.read_text(encoding="utf-8"), "## GitHub Copilot mode")
    for needle in (
        "autodev init --copilot",
        '"escalator": "copilot"',
        "autodev run --escalator copilot",
        "AUTODEV_COPILOT",
    ):
        assert needle in body, f"the '## GitHub Copilot mode' section must mention {needle!r}"


def test_readme_config_table_has_new_keys() -> None:
    text = README.read_text(encoding="utf-8")
    assert "| `escalator` |" in text, "config table needs a row starting '| `escalator` |'"
    assert "| `copilot_model` |" in text, "config table needs a row starting '| `copilot_model` |'"
