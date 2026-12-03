"""Task spec (.autodev/tasks.json, committed) and run state (.autodev/state/, gitignored)."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

AUTODEV_DIR = ".autodev"
STATE_DIR = f"{AUTODEV_DIR}/state"

TODO, DONE, BLOCKED = "todo", "done", "blocked"


@dataclass
class Task:
    """One small unit of work with a shell command that proves it is done."""

    id: str
    title: str
    instructions: str
    files: list[str]
    verify: str
    deps: list[str] = field(default_factory=list)
    context: list[str] = field(default_factory=list)
    requirements: list[str] = field(default_factory=list)
    max_local_attempts: int = 3

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Task:
        known = {f for f in cls.__dataclass_fields__}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"task {d.get('id', '?')}: unknown fields {sorted(unknown)}")
        return cls(**d)


@dataclass
class Spec:
    """Contents of .autodev/tasks.json."""

    project: str
    tasks: list[Task]
    final_verify: str = ""

    def by_id(self) -> dict[str, Task]:
        return {t.id: t for t in self.tasks}


def load_spec(root: Path) -> Spec:
    path = root / AUTODEV_DIR / "tasks.json"
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return Spec(
        project=data.get("project", root.name),
        final_verify=data.get("final_verify", ""),
        tasks=[Task.from_dict(t) for t in data["tasks"]],
    )


def validate_spec(spec: Spec, spec_text: str = "") -> list[str]:
    """Return a list of problems; empty means the spec is runnable."""
    problems: list[str] = []
    ids = [t.id for t in spec.tasks]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        problems.append(f"duplicate task ids: {sorted(dupes)}")
    known = set(ids)
    for t in spec.tasks:
        if not t.verify.strip():
            problems.append(f"{t.id}: empty verify command")
        if not t.files:
            problems.append(f"{t.id}: no files listed")
        if not t.instructions.strip():
            problems.append(f"{t.id}: empty instructions")
        for d in t.deps:
            if d not in known:
                problems.append(f"{t.id}: unknown dependency {d}")
    try:
        topo_order(spec)
    except ValueError as e:
        problems.append(str(e))
    req_ids = set(re.findall(r"\bREQ-\d+\b", spec_text))
    covered = {r for t in spec.tasks for r in t.requirements}
    for r in sorted(req_ids - covered):
        problems.append(f"requirement {r} in SPEC.md is not covered by any task")
    for r in sorted(covered - req_ids):
        if req_ids:
            problems.append(f"task references {r}, which is not in SPEC.md")
    return problems


def topo_order(spec: Spec) -> list[str]:
    """Dependency order (stable: file order among ready tasks). Raises on cycles."""
    deps = {t.id: [d for d in t.deps] for t in spec.tasks}
    order: list[str] = []
    placed: set[str] = set()
    remaining = [t.id for t in spec.tasks]
    while remaining:
        ready = [i for i in remaining if all(d in placed or d not in deps for d in deps[i])]
        if not ready:
            raise ValueError(f"dependency cycle among: {sorted(remaining)}")
        for i in ready:
            order.append(i)
            placed.add(i)
        remaining = [i for i in remaining if i not in placed]
    return order


@dataclass
class TaskState:
    status: str = TODO
    attempts: int = 0
    escalated: bool = False
    reason: str = ""
    commit: str = ""


@dataclass
class RunState:
    """Progress that must survive `git reset --hard` (stored in a gitignored folder)."""

    tasks: dict[str, TaskState] = field(default_factory=dict)
    escalations: int = 0
    escalation_cost_usd: float = 0.0

    def get(self, task_id: str) -> TaskState:
        return self.tasks.setdefault(task_id, TaskState())


def state_path(root: Path) -> Path:
    return root / STATE_DIR / "state.json"


def load_state(root: Path) -> RunState:
    p = state_path(root)
    if not p.exists():
        return RunState()
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    return RunState(
        tasks={k: TaskState(**v) for k, v in data.get("tasks", {}).items()},
        escalations=data.get("escalations", 0),
        escalation_cost_usd=data.get("escalation_cost_usd", 0.0),
    )


def save_state(root: Path, state: RunState) -> None:
    p = state_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(state), indent=2), encoding="utf-8")
    os.replace(tmp, p)


def next_ready(spec: Spec, state: RunState) -> Task | None:
    """First todo task (in dependency order) whose deps are all done.

    Side effect: a todo task whose dependency is blocked becomes blocked too.
    """
    by_id = spec.by_id()
    order = topo_order(spec)
    for tid in order:  # propagate first, so status is accurate even mid-run
        st = state.get(tid)
        bad = [d for d in by_id[tid].deps if state.get(d).status == BLOCKED]
        if st.status == TODO and bad:
            st.status, st.reason = BLOCKED, f"dependency blocked: {', '.join(bad)}"
    for tid in order:
        if state.get(tid).status == TODO and all(
            state.get(d).status == DONE for d in by_id[tid].deps
        ):
            return by_id[tid]
    return None
