"""autodev command line: setup | init | plan-check | run | status | report | reset-task."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from autodev import gitops
from autodev.runner import RunOptions, run, run_verify, write_report
from autodev.tasks import AUTODEV_DIR, BLOCKED, TODO, load_spec, load_state, save_state
from autodev.tasks import validate_spec

TEMPLATES = Path(__file__).resolve().parent / "templates"

DEFAULT_CONFIG = {
    "local_model": "ollama/agent",
    "local_agent": "autodev",
    "escalator": "claude",
    "copilot_model": "",
    "copilot_max_credits": 0,
    "claude_model": "sonnet",
    "claude_budget_usd": 1.0,
    "max_escalations": 5,
    "local_timeout": 900,
    "claude_timeout": 1200,
    "verify_timeout": 600,
    "shell_allow": ["python", "py", "pytest", "ruff", "mypy", "uv", "pip", "node", "npm", "npx"],
}


def load_config(root: Path) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    p = root / AUTODEV_DIR / "config.json"
    if p.exists():
        cfg.update(json.loads(p.read_text(encoding="utf-8-sig")))
    return cfg


ESCALATOR_LABEL = {"claude": "Claude Code CLI", "copilot": "GitHub Copilot CLI"}


def _cli_found(name: str) -> bool:
    """True when the escalator CLI `name` ("claude" or "copilot") can be found."""
    from autodev import agents

    lookup = agents.find_claude if name == "claude" else agents.find_copilot
    try:
        lookup()
    except FileNotFoundError:
        return False
    return True


def default_escalator() -> str:
    """Claude when its CLI is installed, else Copilot when that is, else Claude."""
    if not _cli_found("claude") and _cli_found("copilot"):
        return "copilot"
    return "claude"


def missing_escalator_hint(missing: str) -> list[str]:
    """What to do when the escalator CLI `missing` is not installed."""
    lines = []
    other = "copilot" if missing == "claude" else "claude"
    if other in ESCALATOR_LABEL and _cli_found(other):
        switch = (
            "`autodev init --copilot`"
            if other == "copilot"
            else 'set "escalator": "claude" in .autodev/config.json'
        )
        lines.append(
            f"The {ESCALATOR_LABEL[other]} is installed: run `autodev run --escalator {other}`, "
            f"or {switch} to switch this project."
        )
    lines.append("To run without escalation: `autodev run --no-escalate`.")
    return lines


def make_escalator(cfg: dict, name: str | None = None):
    """The escalation agent named by `name`, or by cfg["escalator"] when name is None."""
    from autodev.agents import ClaudeAgent, CopilotAgent

    value = name if name is not None else cfg["escalator"]
    if value == "claude":
        return ClaudeAgent(
            model=cfg["claude_model"],
            budget_usd=float(cfg["claude_budget_usd"]),
            shell_allow=cfg["shell_allow"],
        )
    if value == "copilot":
        return CopilotAgent(
            model=cfg["copilot_model"],
            shell_allow=cfg["shell_allow"],
            max_credits=float(cfg["copilot_max_credits"]),
        )
    raise ValueError(f"unknown escalator '{value}'; use 'claude' or 'copilot'")


def _read_config_for_update(path: Path) -> dict:
    """An existing config.json as a dict; ValueError if it is not a JSON object."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(str(e)) from e
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def cmd_init(root: Path, args: argparse.Namespace) -> int:
    copilot = getattr(args, "copilot", False)
    d = root / AUTODEV_DIR
    cfg = d / "config.json"
    existing: dict | None = None
    if copilot and cfg.exists():  # check before writing anything, so a bad file changes nothing
        try:
            existing = _read_config_for_update(cfg)
        except ValueError as e:
            print(f"autodev: cannot update {cfg}: {e}")
            print('Fix the file, or set "escalator": "copilot" in it by hand.')
            return 1
    d.mkdir(exist_ok=True)
    for name in ("SPEC.md", "tasks.json"):
        target = d / name
        if target.exists():
            print(f"exists, left alone: {target}")
        else:
            shutil.copy(TEMPLATES / name, target)
            print(f"created {target}")
    (d / ".gitignore").write_text("state/\n", encoding="utf-8")
    (d / "state").mkdir(exist_ok=True)
    if not cfg.exists():
        escalator = "copilot" if copilot else default_escalator()
        if escalator == "copilot" and not copilot:
            print("Claude Code CLI not found, GitHub Copilot CLI found: escalating to Copilot")
        data = dict(DEFAULT_CONFIG, escalator=escalator)
        cfg.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"created {cfg}")
    elif existing is not None and existing.get("escalator") != "copilot":
        existing["escalator"] = "copilot"  # other keys and their order are kept
        cfg.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
        print(f'set "escalator": "copilot" in {cfg}')
    if copilot:
        target = root / ".github" / "prompts" / "autodev-plan.prompt.md"
        if target.exists():
            print(f"exists, left alone: {target}")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(TEMPLATES / "copilot-autodev-plan.prompt.md", target)
            print(f"created {target}")
        skill = root / ".github" / "skills" / "autodev-plan" / "SKILL.md"
        if skill.exists():
            print(f"exists, left alone: {skill}")
        else:
            from autodev.install import skill_text
            skill.parent.mkdir(parents=True, exist_ok=True)
            skill.write_text(skill_text(), encoding="utf-8", newline="\n")
            print(f"created {skill}")
    try:
        chosen = _read_config_for_update(cfg).get("escalator", "claude")
    except ValueError:
        chosen = "claude"
    if copilot:
        where = "VS Code Copilot Chat"
    elif chosen == "copilot":
        where = "Copilot (the `copilot` CLI or VS Code Copilot Chat)"
    else:
        where = "Claude Code"
    print(f"Next: in {where} run /autodev-plan to fill SPEC.md, tasks.json and the tests.")
    return 0


def cmd_setup(_: Path, args: argparse.Namespace) -> int:
    from autodev import install
    from autodev import ollama_setup

    try:
        install.install_planning_commands()
    except OSError as exc:
        print(f"setup failed: {exc}", file=sys.stderr)
        return 1
    install.check_escalators()
    if getattr(args, "skip_ollama", False):
        return 0
    try:
        ollama_setup.setup_ollama()
    except ollama_setup.SetupError as exc:
        print(f"setup failed: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_plan_check(root: Path, args: argparse.Namespace) -> int:
    spec = load_spec(root)
    spec_md = root / AUTODEV_DIR / "SPEC.md"
    text = spec_md.read_text(encoding="utf-8-sig") if spec_md.exists() else ""
    problems = validate_spec(spec, text)
    if not text.strip():
        problems.append("SPEC.md is missing or empty")
    elif "Definition of usable" not in text:
        problems.append("SPEC.md has no 'Definition of usable' section")
    if not spec.final_verify:
        problems.append("tasks.json has no final_verify (the end-to-end check)")
    if args.run_verify:
        cfg = load_config(root)
        for t in spec.tasks:
            ok, _ = run_verify(root, t.verify, cfg["verify_timeout"])
            status = load_state(root).get(t.id).status
            if ok and status == TODO:
                problems.append(f"{t.id}: verify already passes, so it does not test new work")
            print(f"  {t.id}: verify {'passes' if ok else 'fails (good)'}")
    for p in problems:
        print(f"PROBLEM: {p}")
    print(f"{len(spec.tasks)} tasks, {len(problems)} problems")
    return 1 if problems else 0


def cmd_run(root: Path, args: argparse.Namespace) -> int:
    from autodev.agents import LocalAgent

    cfg = load_config(root)
    spec = load_spec(root)
    if problems := validate_spec(spec):
        for p in problems:
            print(f"PROBLEM: {p}")
        return 1
    opts = RunOptions(
        max_escalations=(
            args.max_escalations if args.max_escalations is not None else cfg["max_escalations"]
        ),
        local_timeout=cfg["local_timeout"],
        claude_timeout=cfg["claude_timeout"],
        verify_timeout=cfg["verify_timeout"],
        only=args.only,
    )
    local = LocalAgent(model=cfg["local_model"], agent=cfg["local_agent"])
    escalator = None
    if not args.no_escalate and opts.max_escalations > 0:
        try:
            escalator = make_escalator(cfg, args.escalator)
        except ValueError as e:
            print(f"autodev: {e}")
            return 1
        except FileNotFoundError as e:
            print(f"autodev: {e}")
            for line in missing_escalator_hint(args.escalator or cfg["escalator"]):
                print(line)
            return 1
    state = run(root, spec, local, escalator, opts)
    print(f"report: {root / AUTODEV_DIR / 'state' / 'REPORT.md'}")
    return 0 if all(state.get(t.id).status != BLOCKED for t in spec.tasks) else 2


def cmd_status(root: Path, _: argparse.Namespace) -> int:
    spec = load_spec(root)
    state = load_state(root)
    for t in spec.tasks:
        st = state.get(t.id)
        esc = " [escalated]" if st.escalated else ""
        print(f"{st.status:8} {t.id:12} {t.title}{esc}  {st.reason}")
    print(f"escalations: {state.escalations}, escalation cost: ${state.escalation_cost_usd:.2f}")
    return 0


def cmd_report(root: Path, _: argparse.Namespace) -> int:
    cfg = load_config(root)
    path = write_report(
        root, load_spec(root), load_state(root), RunOptions(verify_timeout=cfg["verify_timeout"])
    )
    print(path.read_text(encoding="utf-8-sig"))
    return 0


def cmd_reset_task(root: Path, args: argparse.Namespace) -> int:
    state = load_state(root)
    spec = load_spec(root)
    targets = (
        [t.id for t in spec.tasks if state.get(t.id).status == BLOCKED]
        if args.task == "blocked"
        else [args.task]
    )
    for tid in targets:
        st = state.get(tid)
        st.status, st.reason, st.attempts, st.escalated = TODO, "", 0, False
        print(f"reset {tid}")
    if args.escalations:
        state.escalations = 0
    save_state(root, state)
    return 0


def cmd_doctor(_: Path, __: argparse.Namespace) -> int:
    from autodev import install
    from autodev import ollama_setup

    print(ollama_setup.gpu_info())
    code = 0
    try:
        result = ollama_setup.check_model()
    except (OSError, ollama_setup.SetupError) as exc:
        print(f"autodev: model check failed: {exc}")
        code = 1
    else:
        for line in ollama_setup.report_model(result):
            print(line)
    install.check_escalators()
    return code


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # model output may hold chars cp1252 can't print
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    p = argparse.ArgumentParser(prog="autodev", description=__doc__)
    p.add_argument("-C", "--project", default=".", help="project root (default: cwd)")
    sub = p.add_subparsers(dest="cmd", required=True)
    ini = sub.add_parser("init", help="create .autodev/ with templates")
    ini.add_argument(
        "--copilot",
        action="store_true",
        help="install the Copilot /autodev-plan prompt and escalate to Copilot",
    )
    setp = sub.add_parser(
        "setup",
        help="install /autodev-plan for Claude Code and Copilot Chat, check CLIs, set up Ollama",
    )
    setp.add_argument(
        "--skip-ollama",
        action="store_true",
        help="only install the /autodev-plan commands and check the CLIs",
    )
    pc = sub.add_parser("plan-check", help="validate spec + tasks before an unattended run")
    pc.add_argument("--run-verify", action="store_true", help="also run every verify command")
    r = sub.add_parser("run", help="work through tasks unattended")
    r.add_argument("--max-escalations", type=int, help="escalations allowed this run")
    r.add_argument("--no-escalate", action="store_true", help="local model only")
    r.add_argument("--only", help="run just this task id")
    r.add_argument("--escalator", default=None, help="claude or copilot (overrides config)")
    sub.add_parser("status", help="show task states")
    sub.add_parser("report", help="regenerate REPORT.md")
    rt = sub.add_parser("reset-task", help="set a task (or 'blocked') back to todo")
    rt.add_argument("task")
    rt.add_argument("--escalations", action="store_true", help="also zero the escalation count")
    sub.add_parser("doctor", help="check the GPU, local model speed and escalator CLIs")
    args = p.parse_args(argv)

    root = Path(args.project).resolve()
    needs_project = args.cmd not in {"init", "setup", "doctor"}
    if needs_project and not (root / AUTODEV_DIR / "tasks.json").exists():
        print(f"no {AUTODEV_DIR}/tasks.json in {root}; run `autodev init` first")
        return 1
    if args.cmd == "init" and not gitops.is_repo(root):
        print(f"warning: {root} is not a git repo; `autodev run` needs one")
    handlers = {
        "init": cmd_init,
        "setup": cmd_setup,
        "doctor": cmd_doctor,
        "plan-check": cmd_plan_check,
        "run": cmd_run,
        "status": cmd_status,
        "report": cmd_report,
        "reset-task": cmd_reset_task,
    }
    return handlers[args.cmd](root, args)


if __name__ == "__main__":
    sys.exit(main())
