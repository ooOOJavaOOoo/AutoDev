"""The unattended loop: local attempts -> loop guard -> capped Claude escalation."""

from __future__ import annotations

import datetime as dt
import sys
from dataclasses import dataclass
from pathlib import Path

from autodev import gitops
from autodev.agents import Agent, run_process
from autodev.loopguard import AttemptRecord, History, error_signature, out_of_scope
from autodev.prompts import build_prompt
from autodev.tasks import (
    BLOCKED,
    DONE,
    STATE_DIR,
    RunState,
    Spec,
    Task,
    load_state,
    next_ready,
    save_state,
)


@dataclass
class RunOptions:
    max_escalations: int = 5
    local_timeout: int = 900
    claude_timeout: int = 1200
    verify_timeout: int = 600
    only: str | None = None
    escalation_disabled: str = ""


@dataclass
class Outcome:
    passed: bool
    kind: str  # passed | failed | no-diff | timeout | agent-error
    verify_output: str = ""
    summary: str = ""
    agent_tail: str = ""
    exit_code: int = 0


class Logger:
    def __init__(self, root: Path) -> None:
        self.path = root / STATE_DIR / "PROGRESS.md"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, msg: str) -> None:
        line = f"[{dt.datetime.now():%H:%M:%S}] {msg}"
        print(line, flush=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def run_verify(root: Path, command: str, timeout: int) -> tuple[bool, str]:
    res = run_process(_shell(command), root, timeout)
    if res.timed_out:
        return False, f"[verify timed out after {timeout}s]\n{res.output}"
    return res.exit_code == 0, res.output


def _shell(command: str) -> list[str]:
    if sys.platform == "win32":
        return ["powershell", "-NoProfile", "-NonInteractive", "-Command", command]
    return ["bash", "-lc", command]


def _last_line(text: str, prefix: str) -> str:
    for line in reversed(text.splitlines()):
        if line.strip().startswith(prefix):
            return line.strip()[:200]
    return ""


def attempt(
    root: Path, task: Task, agent: Agent, prompt: str, timeout: int, opts: RunOptions, log: Logger
) -> tuple[Outcome, float]:
    """One agent run + scope enforcement + verify. Leaves changes in place."""
    res = agent.run(root, task, prompt, timeout)
    out = root / STATE_DIR / "prompts" / f"{task.id}.{agent.name}.out.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(res.output, encoding="utf-8")
    lines = [line.strip() for line in res.output.splitlines() if line.strip()]
    tail = lines[-1][:200] if lines else ""
    if res.timed_out:
        log(f"  {agent.name}: timed out after {timeout}s")
    changed = gitops.changed_files(root)
    stray = out_of_scope(changed, task.files)
    if stray:
        log(f"  reverting out-of-scope edits: {', '.join(stray)}")
        gitops.restore_paths(root, gitops.head(root), stray)
        changed = [c for c in changed if c not in stray]
    ok, vout = run_verify(root, task.verify, opts.verify_timeout)
    note = _last_line(res.output, "STUCK:") or _last_line(res.output, "DONE:")
    if ok:
        return Outcome(True, "passed", vout, note, tail, res.exit_code), res.cost_usd
    if res.timed_out:
        kind = "timeout"
    elif res.exit_code != 0 and not changed:
        kind = "agent-error"
    elif not changed:
        kind = "no-diff"
    else:
        kind = "failed"
    return Outcome(False, kind, vout, note, tail, res.exit_code), res.cost_usd


def work_task(
    root: Path,
    task: Task,
    state: RunState,
    local: Agent,
    escalator: Agent | None,
    opts: RunOptions,
    log: Logger,
) -> None:
    st = state.get(task.id)
    checkpoint = gitops.head(root)
    history = History()
    last_error = ""
    log(f"TASK {task.id}: {task.title}")

    for n in range(1, task.max_local_attempts + 1):
        st.attempts += 1
        save_state(root, state)
        prompt = build_prompt(root, task, history, last_error)
        outcome, _ = attempt(root, task, local, prompt, opts.local_timeout, opts, log)
        if outcome.passed:
            _finish(root, task, state, f"local attempt {n}", log)
            return
        sig = error_signature(outcome.verify_output)
        history.add(AttemptRecord(n, outcome.kind, sig, outcome.summary))
        last_error = outcome.verify_output
        log(f"  local attempt {n}: {outcome.kind} (sig {sig}) {outcome.summary}")
        gitops.reset_to(root, checkpoint)
        save_state(root, state)  # reset never touches state/, but keep it current
        if history.is_looping():
            log("  loop detected: same failure repeated; stopping local attempts")
            break

    if escalator is None or opts.escalation_disabled or state.escalations >= opts.max_escalations:
        if escalator is None:
            why = "escalation disabled"
        elif opts.escalation_disabled:
            why = f"escalation disabled: {opts.escalation_disabled}"
        else:
            why = "escalation cap reached"
        _block(root, task, state, f"local attempts failed; {why}", log)
        return

    state.escalations += 1
    st.escalated = True
    save_state(root, state)
    log(f"  escalating to {escalator.name} ({state.escalations}/{opts.max_escalations})")
    prompt = build_prompt(root, task, history, last_error, for_escalation=True)
    outcome, cost = attempt(root, task, escalator, prompt, opts.claude_timeout, opts, log)
    state.escalation_cost_usd += cost
    _append_escalation_log(root, task, outcome, cost)
    if outcome.passed:
        _finish(root, task, state, f"escalated (${cost:.2f})", log)
        return
    log(f"  {escalator.name} exited {outcome.exit_code}: {outcome.agent_tail}")
    gitops.reset_to(root, checkpoint)
    if outcome.kind == "agent-error":
        opts.escalation_disabled = f"{escalator.name} failed to run"
        log(
            f"  no more escalations this run: {escalator.name} failed to run; see .autodev/state/prompts/{task.id}.{escalator.name}.out.txt"
        )
    _block(
        root, task, state, f"escalation failed: {outcome.kind} {outcome.summary or outcome.agent_tail}", log
    )


def _finish(root: Path, task: Task, state: RunState, how: str, log: Logger) -> None:
    st = state.get(task.id)
    if gitops.is_clean(root):  # verify already passed: earlier tasks did the work
        st.commit = gitops.head(root)
        how += ", no changes needed"
    else:
        try:
            st.commit = gitops.commit_all(
                root, f"feat({task.id}): {task.title}\n\nautodev: {how}"
            )
        except gitops.GitError as e:
            log(f"  commit failed: {e}")
            gitops.reset_to(root, gitops.head(root))
            _block(root, task, state, f"commit failed: {e}", log)
            return
    st.status, st.reason = DONE, how
    save_state(root, state)
    log(f"  DONE via {how} -> {st.commit[:8]}")


def _block(root: Path, task: Task, state: RunState, reason: str, log: Logger) -> None:
    st = state.get(task.id)
    st.status, st.reason = BLOCKED, reason
    save_state(root, state)
    log(f"  BLOCKED: {reason}")


def _append_escalation_log(root: Path, task: Task, outcome: Outcome, cost: float) -> None:
    p = root / STATE_DIR / "escalations.log"
    with p.open("a", encoding="utf-8") as f:
        f.write(
            f"{dt.datetime.now().isoformat(timespec='seconds')}\t{task.id}\t"
            f"{outcome.kind}\t${cost:.4f}\t{outcome.summary}\t{outcome.agent_tail}\n"
        )


def preflight(root: Path) -> str | None:
    """Return an error message if the repo is not safe to run in."""
    if not gitops.is_repo(root):
        return f"{root} is not a git repository"
    if not gitops.is_clean(root):
        return "working tree has uncommitted changes; commit or stash them first"
    return None


def ensure_run_branch(root: Path, log: Logger) -> None:
    branch = gitops.current_branch(root)
    if branch.startswith("autodev/"):
        log(f"continuing on branch {branch}")
        return
    name = f"autodev/run-{dt.datetime.now():%Y%m%d-%H%M}"
    gitops.create_branch(root, name)
    log(f"created branch {name} from {branch}")


def run(
    root: Path,
    spec: Spec,
    local: Agent,
    escalator: Agent | None,
    opts: RunOptions,
) -> RunState:
    log = Logger(root)
    if err := preflight(root):
        raise SystemExit(f"autodev: {err}")
    ensure_run_branch(root, log)
    state = load_state(root)
    try:
        while True:
            task = next_ready(spec, state)
            save_state(root, state)
            if task is None:
                break
            if opts.only and task.id != opts.only:
                log(f"skipping {task.id} (--only {opts.only})")
                break
            work_task(root, task, state, local, escalator, opts, log)
            if opts.only:
                break
    except KeyboardInterrupt:
        log("interrupted; rolling back the in-progress task")
        gitops.reset_to(root, gitops.head(root))
        save_state(root, state)
        raise
    write_report(root, spec, state, opts)
    return state


def write_report(root: Path, spec: Spec, state: RunState, opts: RunOptions) -> Path:
    lines = [f"# autodev report: {spec.project}", f"_{dt.datetime.now():%Y-%m-%d %H:%M}_", ""]
    counts = {DONE: 0, BLOCKED: 0, "todo": 0}
    rows = []
    for t in spec.tasks:
        st = state.get(t.id)
        counts[st.status] = counts.get(st.status, 0) + 1
        esc = "yes" if st.escalated else ""
        rows.append(f"| {t.id} | {t.title} | {st.status} | {st.attempts} | {esc} | {st.reason} |")
    lines += [
        f"**Done:** {counts[DONE]}  **Blocked:** {counts[BLOCKED]}  **Todo:** {counts['todo']}",
        f"**Escalations:** {state.escalations} (cap {opts.max_escalations} per run), "
        f"**Escalation cost:** ${state.escalation_cost_usd:.2f}",
        "",
    ]
    if spec.final_verify and counts["todo"] == 0:
        ok, out = run_verify(root, spec.final_verify, opts.verify_timeout * 2)
        lines += [
            f"## Final verify: {'PASS' if ok else 'FAIL'}",
            f"`{spec.final_verify}`",
            "```",
            out[-3000:],
            "```",
            "",
        ]
    lines += [
        "| Task | Title | Status | Local attempts | Escalated | Notes |",
        "|---|---|---|---|---|---|",
        *rows,
    ]
    blocked = [t for t in spec.tasks if state.get(t.id).status == BLOCKED]
    if blocked:
        lines += [
            "",
            "## Next steps",
            "Blocked tasks usually need smaller scope or clearer instructions. Edit them in "
            "`.autodev/tasks.json`, then `autodev reset-task <id>` and `autodev run` again.",
        ]
    path = root / STATE_DIR / "REPORT.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path

