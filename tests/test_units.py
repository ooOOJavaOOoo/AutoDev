from __future__ import annotations

import json

import pytest

from autodev.loopguard import AttemptRecord, History, error_signature, out_of_scope
from autodev.tasks import BLOCKED, RunState, Spec, Task, next_ready, validate_spec


def task(tid: str, deps: list[str] | None = None, reqs: list[str] | None = None) -> Task:
    return Task(
        id=tid,
        title=tid,
        instructions="do it",
        files=["a.py"],
        verify="true",
        deps=deps or [],
        requirements=reqs or [],
    )


def test_validate_finds_cycle_unknown_dep_and_uncovered_requirement() -> None:
    spec = Spec("p", [task("A", ["B"]), task("B", ["A"]), task("C", ["Z"], ["REQ-001"])])
    problems = "\n".join(validate_spec(spec, "REQ-001 x\nREQ-002 y"))
    assert "cycle" in problems
    assert "unknown dependency Z" in problems
    assert "REQ-002" in problems and "REQ-001 in SPEC" not in problems


def test_next_ready_propagates_blocked() -> None:
    spec = Spec("p", [task("A"), task("B", ["A"]), task("C", ["B"]), task("D")])
    state = RunState()
    state.get("A").status = BLOCKED
    nxt = next_ready(spec, state)
    assert nxt is not None and nxt.id == "D"
    assert state.get("B").status == BLOCKED and state.get("C").status == BLOCKED


def test_error_signature_ignores_timings_and_paths() -> None:
    a = "FAILED tests/x.py::t - assert 1 == 2\nC:\\tmp\\a\\x.py:12: Error\n1 failed in 0.13s"
    b = "FAILED tests/x.py::t - assert 1 == 2\nC:\\tmp\\b\\x.py:40: Error\n1 failed in 2.5s"
    c = "FAILED tests/x.py::t - assert 3 == 2\n1 failed in 0.1s"
    assert error_signature(a) == error_signature(b)
    assert error_signature(a) != error_signature(c)


def test_history_loop_detection() -> None:
    h = History()
    h.add(AttemptRecord(1, "failed", "aaa"))
    assert not h.is_looping()
    h.add(AttemptRecord(2, "failed", "bbb"))
    assert not h.is_looping()
    h.add(AttemptRecord(3, "failed", "aaa"))
    assert h.is_looping()


def test_requirement_blocks_include_sub_bullets() -> None:
    from autodev.prompts import _requirement_blocks

    spec = (
        "## Requirements\n"
        "- REQ-001 **Paging.**\n"
        "  - page >= 1\n"
        "\n"
        "  - limit <= 100\n"
        "- REQ-002 Errors are 400.\n"
        "  - detail text\n"
        "- REQ-003 Other.\n"
        "## Non-goals\n"
    )
    got = _requirement_blocks(spec, ["REQ-001", "REQ-003"])
    assert got == ["- REQ-001 **Paging.**", "  - page >= 1", "  - limit <= 100", "- REQ-003 Other."]


def test_out_of_scope_globs() -> None:
    assert out_of_scope(["app/a.py", "tests/t.py"], ["app/*.py"]) == ["tests/t.py"]
    assert out_of_scope(["app/sub/b.py"], ["app/**"]) == []
    assert out_of_scope(["x.py"], ["x.py"]) == []


def test_configure_opencode_adds_model_without_replacing_existing_settings(tmp_path) -> None:
    from autodev.ollama_setup import MODEL_NAME, configure_opencode

    config_path = tmp_path / "opencode.json"
    config_path.write_text(
        json.dumps(
            {
                "theme": "dark",
                "providers": {"ollama": {"models": {"other": {"modelID": "other-model"}}}},
            }
        ),
        encoding="utf-8",
    )
    agent_template = tmp_path / "agent-template.md"
    agent_template.write_text("agent config", encoding="utf-8")

    configure_opencode(config_path, agent_template)

    saved = json.loads(config_path.read_text(encoding="utf-8"))
    assert saved["theme"] == "dark"
    assert saved["providers"]["ollama"]["models"]["other"]["modelID"] == "other-model"
    assert saved["providers"]["ollama"]["models"]["agent"] == {
        "modelID": MODEL_NAME,
        "limit": {"context": 49152, "output": 8192},
    }
    assert (tmp_path / "agents" / "autodev.md").read_text(encoding="utf-8") == "agent config"


def test_configure_opencode_does_not_replace_existing_agent_file(tmp_path) -> None:
    from autodev.ollama_setup import configure_opencode

    config_path = tmp_path / "opencode.json"
    agent_path = tmp_path / "agents" / "autodev.md"
    agent_path.parent.mkdir()
    agent_path.write_text("custom agent", encoding="utf-8")
    agent_template = tmp_path / "agent-template.md"
    agent_template.write_text("bundled agent", encoding="utf-8")

    configure_opencode(config_path, agent_template)

    assert agent_path.read_text(encoding="utf-8") == "custom agent"


def test_setup_command_runs_without_project_autodev_files(tmp_path, monkeypatch) -> None:
    from autodev import ollama_setup
    from autodev.cli import main

    monkeypatch.setattr(ollama_setup, "setup_ollama", lambda: None)

    assert main(["--project", str(tmp_path), "setup"]) == 0


def test_setup_is_windows_only(monkeypatch) -> None:
    from autodev import ollama_setup

    monkeypatch.setattr(ollama_setup.sys, "platform", "linux")

    with pytest.raises(ollama_setup.SetupError, match="Windows only"):
        ollama_setup.setup_ollama()
