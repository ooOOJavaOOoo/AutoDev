"""Reports and status must not say 'Claude cost' now that Copilot can escalate (REQ-007)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from autodev.runner import RunOptions, write_report
from autodev.tasks import RunState, Spec, Task, save_state


def make_spec() -> Spec:
    task = Task(id="T1", title="add", instructions="x", files=["a.py"], verify="true")
    return Spec(project="demo", tasks=[task], final_verify="")


def test_report_says_escalation_cost(tmp_path: Path) -> None:
    (tmp_path / ".autodev" / "state").mkdir(parents=True)
    state = RunState(escalations=2, escalation_cost_usd=1.5)
    path = write_report(tmp_path, make_spec(), state, RunOptions(max_escalations=5))
    text = path.read_text(encoding="utf-8")
    assert "**Escalation cost:** $1.50" in text, f"REPORT.md must say 'Escalation cost':\n{text}"
    assert "Claude cost" not in text, f"REPORT.md must not say 'Claude cost':\n{text}"


def test_status_says_escalation_cost(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    from autodev.cli import main

    ad = tmp_path / ".autodev"
    ad.mkdir()
    (ad / "tasks.json").write_text(
        json.dumps(
            {
                "project": "demo",
                "tasks": [
                    {
                        "id": "T1",
                        "title": "add",
                        "instructions": "x",
                        "files": ["a.py"],
                        "verify": "true",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    save_state(tmp_path, RunState(escalations=3, escalation_cost_usd=0.25))

    assert main(["-C", str(tmp_path), "status"]) == 0
    out = capsys.readouterr().out
    assert "escalations: 3, escalation cost: $0.25" in out, f"status output was:\n{out}"
    assert "Claude cost" not in out, f"status must not say 'Claude cost':\n{out}"
