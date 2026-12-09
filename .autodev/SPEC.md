# SPEC: autodev GitHub Copilot mode

## Goal
autodev normally uses Claude for two jobs: planning (the `/autodev-plan` slash command in Claude Code) and rescuing stuck tasks (escalation through `claude -p`). This work adds an optional **GitHub Copilot mode**. Users with a Copilot subscription and no Claude subscription can then escalate stuck tasks to the GitHub Copilot CLI (`copilot -p ...`) and write plans with a Copilot prompt file (`/autodev-plan` in VS Code Copilot Chat). Claude stays the default, and nothing changes for existing users.

## Stack
- Language/runtime: Python 3.11+ (this machine runs 3.14). Standard library only; no new dependencies.
- Tests: pytest. Run all tests with `python -m pytest -q`. Lines stay under 100 characters.
- The code lives in the `autodev/` package: `agents.py` (agent classes), `cli.py` (argparse CLI), `runner.py` (the loop and the report), `templates/` (files copied by `autodev init`).

## Requirements
- REQ-001: `autodev.agents.find_copilot() -> str` returns the `AUTODEV_COPILOT` environment variable when it is set and non-empty. Otherwise it returns `shutil.which("copilot")` when that finds something. Otherwise it raises `FileNotFoundError("GitHub Copilot CLI not found; set AUTODEV_COPILOT")`.
- REQ-002: `autodev.agents.CopilotAgent(model: str = "", shell_allow: list[str] | None = None)` has `name = "copilot"`. Its `exe` attribute comes from `find_copilot()`. Its `shell_allow` defaults to `DEFAULT_SHELL_ALLOW`. `CopilotAgent.build_cmd(prompt_file: Path) -> list[str]` returns exactly, in order:
    `[exe, "-p", f"Do the task described in the file {prompt_file}. Follow its rules exactly.", "--no-color", "--allow-tool", "write", "--allow-tool", "shell(<c>:*)" (one pair per entry c in shell_allow, in order), "--deny-tool", "shell(git:*)"]`.
    When `model` is non-empty, `"--model", model` is appended at the end. When it is empty, no `--model` flag appears. The list never contains `--allow-all-tools`.
- REQ-003: `CopilotAgent.run(root, task, prompt, timeout) -> AgentResult` writes the prompt to `root/.autodev/state/prompts/<task.id>.copilot.md` with the existing `_write_prompt(root, task, prompt, "copilot")`. It runs `self.build_cmd(<that path>)` with `run_process(cmd, root, timeout)` (no stdin) and returns that result with `cost_usd == 0.0`, because Copilot reports no dollar cost.
- REQ-004: `autodev.cli.DEFAULT_CONFIG` gains `"escalator": "claude"` and `"copilot_model": ""`. `load_config` returns these defaults when `config.json` does not set them.
- REQ-005: `autodev.cli.make_escalator(cfg: dict, name: str | None = None)` returns the escalation agent. `name` overrides `cfg["escalator"]` when it is not None.
    - `"claude"` gives `ClaudeAgent(model=cfg["claude_model"], budget_usd=float(cfg["claude_budget_usd"]), shell_allow=cfg["shell_allow"])`.
    - `"copilot"` gives `CopilotAgent(model=cfg["copilot_model"], shell_allow=cfg["shell_allow"])`.
    - Any other value raises `ValueError(f"unknown escalator '{value}'; use 'claude' or 'copilot'")`.
- REQ-006: `autodev run` accepts `--escalator NAME` (a plain string option with default None and no argparse `choices`, so `make_escalator` reports bad names). `cmd_run` builds the escalator with `make_escalator(cfg, args.escalator)` whenever escalation is enabled. If that raises `ValueError` or `FileNotFoundError`, `cmd_run` prints `autodev: <message>` and returns 1 without starting the run.
- REQ-007: Reports don't name Claude when Copilot may be the escalator. `write_report` writes `**Escalation cost:** $X.XX` instead of `**Claude cost:** $X.XX`. `autodev status` prints `escalations: N, escalation cost: $X.XX` instead of `..., Claude cost: ...`.
- REQ-008: The new file `autodev/templates/copilot-autodev-plan.prompt.md` is a VS Code Copilot prompt file holding the planning instructions.
    - It starts with a `---` frontmatter block that contains `description:` and `agent: agent`.
    - Its body is the body of `claude/commands/autodev-plan.md`, with every `## Step N` heading kept.
    - The line `Input: $ARGUMENTS` becomes `Input: ${input:idea:Product idea, or path to a PRD}`. The string `$ARGUMENTS` must not appear anywhere in the file.
- REQ-009: `autodev init --copilot` does everything plain `autodev init` does, plus three things:
    - It copies `templates/copilot-autodev-plan.prompt.md` to `<project>/.github/prompts/autodev-plan.prompt.md`, creating folders as needed. If that file already exists, it leaves it alone and prints `exists, left alone: <path>`.
    - A newly created `config.json` contains `"escalator": "copilot"`. An existing `config.json` gets `"escalator": "copilot"` with every other key kept, and init prints `set "escalator": "copilot" in <path>`; a config already set to copilot is not rewritten. If the existing config is not a JSON object, init prints `autodev: cannot update <path>: <error>`, changes nothing, and returns 1. Plain `autodev init` never modifies an existing `config.json`.
    - The final hint line reads `Next: in VS Code Copilot Chat run /autodev-plan to fill SPEC.md, tasks.json and the tests.`
    Plain `autodev init` (without `--copilot`) creates no `.github` folder and writes `"escalator": "claude"`.
- REQ-010: README.md documents the mode. It has a `## GitHub Copilot mode` section that mentions `autodev init --copilot`, `"escalator": "copilot"`, `autodev run --escalator copilot`, and `AUTODEV_COPILOT`. Its configuration table has rows for `escalator` and `copilot_model`.

## Non-goals
- Using Copilot as the *local* agent. The local loop stays OpenCode + Ollama.
- Tracking Copilot cost or premium requests. The cost is always 0.0. `--max-escalations` / `max_escalations` is the cap.
- Installing the Copilot CLI or logging into it. `autodev setup` is unchanged.
- Changing `claude/commands/autodev-plan.md`, `prompts.py`, `loopguard.py`, `tasks.py`, `gitops.py`, or `ollama_setup.py`.
- Renaming the `claude_timeout`, `claude_model` or `claude_budget_usd` config keys. `claude_timeout` stays the timeout for any escalator.

## Conventions
- Keep the existing style: `from __future__ import annotations`, type hints, and `# fmt: skip` on long command lists like the ones in `ClaudeAgent.run`.
- New agent code goes in `autodev/agents.py` next to `ClaudeAgent`. New CLI code goes in `autodev/cli.py`.
- Import the agent classes inside functions (`from autodev.agents import ...`), as `cmd_run` already does, so that `import autodev.cli` stays cheap.
- Error messages are plain strings, exactly as written above. The tests match them literally.
- Tests never call the real `copilot`, `claude` or `opencode`. They set `AUTODEV_COPILOT`, `AUTODEV_CLAUDE` and `AUTODEV_OPENCODE` to fake paths or scripts.

## Definition of usable
The product is usable when all of these pass. This is `final_verify` in tasks.json.
1. `python -m pytest -q`: all unit and runner tests pass, including the new Copilot tests.
2. `python -m pytest -q tests/test_copilot_e2e.py`: end-to-end smoke test. `autodev run` (through `autodev.cli.main`) runs against a temporary git repo with a fake OpenCode that does nothing and a fake `copilot` script (through `AUTODEV_COPILOT`) that writes the fix. The local attempts fail, the task escalates to Copilot and becomes `done`, and the fake receives `-p` and `--deny-tool shell(git:*)`. This runs once with `"escalator": "copilot"` in config.json and once with `--escalator copilot`.
