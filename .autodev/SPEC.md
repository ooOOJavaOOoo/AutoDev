# SPEC: Copilot parity (plan in Copilot Chat, escalate to the Copilot CLI, setup installs both)

## Goal
autodev already has a GitHub Copilot mode (`autodev init --copilot`, `"escalator": "copilot"`, `CopilotAgent`). This work makes it behave the same as the default Claude path:
- `autodev setup` installs `/autodev-plan` for **both** Claude Code (`~/.claude/commands/autodev-plan.md`) and VS Code Copilot Chat (the VS Code user `prompts` folder), and reports whether the `claude` and `copilot` CLIs can be found.
- Planning with `/autodev-plan` in Copilot Chat runs `autodev init --copilot`, so stuck tasks escalate to the Copilot CLI.
- The Copilot escalation call mirrors the Claude one: non-interactive, response-only output, an optional per-call cap (`--max-ai-credits`, like Claude's `--max-budget-usd`), and the same fallback lookup for the CLI's install folder.

## Stack
- Python 3.11+ (this machine runs 3.14), standard library only, no new dependencies.
- Tests: pytest. Run everything with `python -m pytest -q`. Lines stay under 100 characters (`ruff` line-length 100).
- Package `autodev/`: `agents.py` (agent classes, `find_*` lookups), `cli.py` (argparse CLI), `install.py` (NEW: installs planning commands, checks CLIs), `ollama_setup.py` (unchanged), `templates/` (files that autodev copies).

## Requirements
- REQ-001: `autodev.agents.find_copilot() -> str` checks, in order:
    1. the `AUTODEV_COPILOT` environment variable when it is set and non-empty;
    2. `shutil.which("copilot")`;
    3. NEW: `Path(os.environ.get("LOCALAPPDATA", "")) / "GitHubCopilotCLI" / "copilot.exe"` when `.is_file()` is true (returned as `str`).
    Otherwise it raises `FileNotFoundError("GitHub Copilot CLI not found; set AUTODEV_COPILOT")`.
- REQ-002: `autodev.agents.CopilotAgent(model: str = "", shell_allow: list[str] | None = None, max_credits: float = 0.0)` stores `self.max_credits = max_credits`. `build_cmd(prompt_file: Path) -> list[str]` returns exactly, in order:
    `[exe, "-p", f"Do the task described in the file {prompt_file}. Follow its rules exactly.", "--no-color", "--silent", "--no-ask-user", "--allow-tool", "write", ("--allow-tool", f"shell({c}:*)" for each c in shell_allow, in order), "--deny-tool", "shell(git:*)"]`
    then `"--max-ai-credits", f"{max_credits:g}"` only when `max_credits > 0`,
    then `"--model", model` only when `model` is non-empty (always the last two items).
    Never `--allow-all-tools`, `--allow-all` or `--yolo`.
- REQ-003: `autodev.cli.DEFAULT_CONFIG` gains `"copilot_max_credits": 0`. `make_escalator(cfg, "copilot")` returns `CopilotAgent(model=cfg["copilot_model"], shell_allow=cfg["shell_allow"], max_credits=float(cfg["copilot_max_credits"]))`. The Claude branch is unchanged.
- REQ-004: `autodev/templates/claude-autodev-plan.md` is a byte-for-byte copy (after turning CRLF into LF) of `claude/commands/autodev-plan.md`, so `pip install` ships the Claude command.
- REQ-005: `autodev/templates/copilot-autodev-plan.prompt.md` makes Copilot Chat plans escalate to Copilot:
    - In Step 2, the text `(run \`autodev init\` first if \`.autodev/\` is missing)` is replaced by the sentence: ``First run `autodev init --copilot` in the terminal, even if `.autodev/` exists: it keeps SPEC.md, tasks.json and your other settings, and sets `"escalator": "copilot"` so stuck tasks escalate to the GitHub Copilot CLI.``
    - In Step 5 item 3, the commit list also names `.github/prompts/autodev-plan.prompt.md` (init creates it, and `autodev run` refuses a dirty working tree).
    - In Step 5 item 4, the start command line also says that stuck tasks go to the GitHub Copilot CLI (the text `GitHub Copilot CLI` appears in that item).
    - `claude/commands/autodev-plan.md` is NOT changed.
- REQ-006: new module `autodev/install.py` with:
    - `TEMPLATES = Path(__file__).resolve().parent / "templates"`.
    - `claude_commands_dir() -> Path`: `Path(os.environ["CLAUDE_CONFIG_DIR"]) / "commands"` when that variable is set and non-empty, else `Path.home() / ".claude" / "commands"`.
    - `vscode_prompt_dirs() -> list[Path]`: when `AUTODEV_VSCODE_USER` is set and non-empty, `[Path(it) / "prompts"]` only. Otherwise a base folder by `sys.platform`: `"win32"` -> `Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")`; `"darwin"` -> `Path.home() / "Library" / "Application Support"`; anything else -> `Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")`. The result is `[base / "Code" / "User" / "prompts"]`, plus `base / "Code - Insiders" / "User" / "prompts"` when `base / "Code - Insiders" / "User"` is a directory.
    - `install_file(src: Path, dest: Path) -> str`: returns `"up to date"` when `dest` exists with the same bytes as `src` (and does not write it). Otherwise creates parent folders, copies the bytes, and returns `"updated"` if `dest` existed before, else `"created"`.
    - `install_planning_commands() -> list[tuple[str, Path]]`: installs `TEMPLATES / "claude-autodev-plan.md"` to `claude_commands_dir() / "autodev-plan.md"`, then `TEMPLATES / "copilot-autodev-plan.prompt.md"` to `d / "autodev-plan.prompt.md"` for each `d` in `vscode_prompt_dirs()`. For each one it prints `f"{status}: {dest}"` and returns the `(status, dest)` pairs in that order.
- REQ-007: `autodev.install.check_escalators() -> dict[str, str | None]` calls `autodev.agents.find_claude()` and `autodev.agents.find_copilot()` (look them up through the module, `agents.find_claude()`, so tests can monkeypatch them). It returns `{"claude": path_or_None, "copilot": path_or_None}` (None when the lookup raised `FileNotFoundError`) and prints one line per CLI:
    - found: `f"found {name}: {path}"`
    - claude missing: `missing claude: install Claude Code (https://claude.ai/download) or set AUTODEV_CLAUDE`
    - copilot missing: `missing copilot: install it with 'winget install GitHub.Copilot' or 'npm install -g @github/copilot', run 'copilot login', or set AUTODEV_COPILOT`
    - when both are missing, a final line: `no escalator found; autodev run --no-escalate still works`
- REQ-008: `autodev setup` (`cmd_setup` in `cli.py`) first calls `install_planning_commands()` and then `check_escalators()`, on every platform, before Ollama. If `install_planning_commands()` raises `OSError`, it prints `setup failed: <error>` to stderr and returns 1. A new flag `autodev setup --skip-ollama` stops after those two steps and returns 0. Without the flag it then runs `setup_ollama()` as before (`SetupError` -> `setup failed: ...`, return 1). Missing CLIs never make setup fail.
- REQ-009: Docs.
    - README.md: the "Manual setup" list says that `autodev setup` installs `/autodev-plan` for both Claude Code and VS Code Copilot Chat, and mentions `autodev setup --skip-ollama`. It no longer tells the user to copy `claude/commands/autodev-plan.md` by hand. The config table has a row starting `` | `copilot_max_credits` | ``. The `## GitHub Copilot mode` section mentions `copilot_max_credits` and `winget install GitHub.Copilot`.
    - setup-agent-instructions.md: has a step that checks `copilot --version` and installs the Copilot CLI with `winget install GitHub.Copilot` (or `npm install -g @github/copilot`) and `copilot login`. The old manual planning-command step (download from `raw.githubusercontent.com` or copy) is replaced by: `autodev setup` installs it. The string `raw.githubusercontent.com` no longer appears.

## Non-goals
- No `autodev init --claude` flag; the Claude planning command stays unchanged.
- No Copilot cost tracking: `cost_usd` stays 0.0, and `--usage-output-file` is not used.
- No change to the local agent (OpenCode + Ollama), `runner.py`, `prompts.py`, `loopguard.py`, `tasks.py`, `gitops.py` or `ollama_setup.py`.
- Don't install the Claude or Copilot CLIs from Python. `check_escalators` only reports.
- Don't remove `claude/commands/autodev-plan.md` or the project-level `.github/prompts` copy made by `init --copilot`.

## Conventions
- Keep the existing style: `from __future__ import annotations`, type hints, `# fmt: skip` on long command lists.
- Import agent classes and the install module inside functions in `cli.py` (as `cmd_run` does) so `import autodev.cli` stays cheap.
- Messages are plain strings exactly as written above; tests match them literally.
- Tests never call the real `claude`, `copilot`, `opencode` or `ollama`, and never write to the real home folder. They set `AUTODEV_CLAUDE`, `AUTODEV_COPILOT`, `CLAUDE_CONFIG_DIR`, `AUTODEV_VSCODE_USER`, `APPDATA` and `LOCALAPPDATA` to temporary paths.

## Definition of usable
The product is usable when all of these pass (this is `final_verify` in tasks.json):
1. `python -m pytest -q`: the whole suite, old Copilot-mode tests included.
2. `python -m pytest -q tests/test_setup_e2e.py`: end-to-end smoke test. With `CLAUDE_CONFIG_DIR` and `AUTODEV_VSCODE_USER` pointed at temporary folders and fake CLIs in `AUTODEV_CLAUDE` / `AUTODEV_COPILOT`, `autodev setup --skip-ollama` (through `autodev.cli.main`) installs both `/autodev-plan` files with the template contents and reports both CLIs as found. A second run reports `up to date`. Then `autodev init --copilot` in a fresh project sets `"escalator": "copilot"`, and `make_escalator` builds a `CopilotAgent` whose command has `--silent` and `--no-ask-user`.
3. `python -m pytest -q tests/test_copilot_e2e.py`: `autodev run` escalates a stuck task to a fake Copilot CLI and the task ends `done`.
