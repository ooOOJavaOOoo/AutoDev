"""Build a fresh, bounded prompt for each attempt (no reused chat history)."""

from __future__ import annotations

import re
from pathlib import Path

from autodev.loopguard import History
from autodev.tasks import AUTODEV_DIR, Task

FILE_CHAR_LIMIT = 8_000
TOTAL_FILE_BUDGET = 40_000
ERROR_TAIL = 3_000
SPEC_LIMIT = 3_000


def _spec_excerpt(root: Path, task: Task) -> str:
    spec = root / AUTODEV_DIR / "SPEC.md"
    if not spec.exists():
        return ""
    text = spec.read_text(encoding="utf-8-sig", errors="replace")
    if task.requirements:
        lines = _requirement_blocks(text, task.requirements)
        if lines:
            return "\n".join(lines)[:SPEC_LIMIT]
    return text[:SPEC_LIMIT]


def _requirement_blocks(text: str, req_ids: list[str]) -> list[str]:
    """Each line naming a wanted REQ id, plus its indented continuation lines."""
    out: list[str] = []
    all_lines = text.splitlines()
    i = 0
    while i < len(all_lines):
        line = all_lines[i]
        if any(re.search(rf"\b{re.escape(r)}\b", line) for r in req_ids):
            indent = len(line) - len(line.lstrip())
            out.append(line)
            i += 1
            while i < len(all_lines):
                nxt = all_lines[i]
                if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent:
                    break
                if nxt.strip():
                    out.append(nxt)
                i += 1
            continue
        i += 1
    return out


def _file_blocks(root: Path, paths: list[str], label: str, budget: int) -> tuple[str, int]:
    parts = []
    for p in paths:
        if any(ch in p for ch in "*?["):
            continue
        f = root / p
        if not f.is_file():
            if label == "may change":
                parts.append(f"### {p} ({label})\n(does not exist yet — create it)\n")
            continue
        body = f.read_text(encoding="utf-8-sig", errors="replace")
        if len(body) > FILE_CHAR_LIMIT:
            body = body[:FILE_CHAR_LIMIT] + "\n... [truncated; read the file for the rest]"
        if budget - len(body) < 0:
            parts.append(f"### {p} ({label})\n(too large to include; read it with your tools)\n")
            continue
        budget -= len(body)
        parts.append(f"### {p} ({label})\n```\n{body}\n```\n")
    return "\n".join(parts), budget


def build_prompt(
    root: Path,
    task: Task,
    history: History,
    last_error: str = "",
    for_escalation: bool = False,
) -> str:
    out = [f"# TASK {task.id}: {task.title}", "", task.instructions.strip(), ""]
    out += ["## Files you may change", *[f"- {f}" for f in task.files], ""]
    out += ["## Verify command (must exit 0)", f"`{task.verify}`", ""]
    spec = _spec_excerpt(root, task)
    if spec:
        out += ["## Relevant product spec", spec, ""]
    blocks, budget = _file_blocks(root, task.files, "may change", TOTAL_FILE_BUDGET)
    ctx, _ = _file_blocks(root, task.context, "read-only context", budget)
    if blocks or ctx:
        out += ["## Current file contents", blocks, ctx]
    if history.records:
        out += ["## Previous attempts (all were rolled back)", history.describe(), ""]
    if last_error:
        out += [
            "## Output of the verify command from the last attempt",
            "```",
            last_error[-ERROR_TAIL:],
            "```",
            "Fix the cause of this failure. Do not repeat the same approach.",
            "",
        ]
    if for_escalation:
        out += [
            "## Note",
            "A smaller local model failed this task. Diagnose why, implement it, "
            "run the verify command, and stop when it passes. Only change the listed files.",
        ]
    else:
        out += ["When the verify command passes, reply `DONE: <summary>` and stop."]
    return "\n".join(out)
