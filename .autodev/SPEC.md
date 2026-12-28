# SPEC: Copilot parity, visible escalation failures, and a measured local-model check

## Goal
autodev already has a GitHub Copilot mode (`autodev init --copilot`, `"escalator": "copilot"`, `CopilotAgent`). This work makes it behave like the default Claude path, and makes escalation failures visible:
- `autodev setup` installs `/autodev-plan` for **both** Claude Code (`~/.claude/commands/autodev-plan.md`) and Copilot: as a Copilot **skill** (`~/.copilot/skills/autodev-plan/SKILL.md`, used by the Copilot CLI and by VS Code chat in the Copilot harness, which ignores `.prompt.md` files) and as a VS Code prompt file (VS Code user `prompts` folder, used by the Local harness). It also reports whether the `claude` and `copilot` CLIs can be found.
- Planning with `/autodev-plan` in Copilot Chat runs `autodev init --copilot`, so stuck tasks escalate to the Copilot CLI.
- The Copilot escalation call mirrors the Claude one: non-interactive, response-only output, an optional per-call cap (`--max-ai-credits`, like Claude's `--max-budget-usd`), and a fallback lookup for the CLI's install folder.
- Reported bug: with Copilot, "tasks don't complete; they keep creating and rolling back the same files". Reproduced: when the escalator cannot run (not logged in, bad model, no quota), it exits non-zero with a one-line reason, autodev discards that reason (`BLOCKED: escalation failed: agent-error`), and every later task repeats local attempts, then the same failed escalation, then a rollback. Fix: save and log the reason, and stop escalating for the rest of the run once the escalator fails to run.
- Reported: "only 35-40 tokens/second" from the local model. Measured on the documented setup (RTX 3080 12 GB, Ollama 0.40.25): the model built from `templates/Modelfile.qwen3.5-9b-fast` runs fully on the GPU at 100-118 tokens/s with context 49152, with or without the `OLLAMA_*` settings (the KV-cache type made no measurable difference). So the setup is right, and 35-40 tokens/s means part of the model runs on the CPU (VRAM taken by other programs or models, or a smaller card) or the GPU itself is slower. Setup never checked. Fix: `autodev setup` ends with a measured model check, and a new `autodev doctor` command prints the same report (GPU, tokens/s, GPU share, context, other loaded models, escalator CLIs) with a specific warning per problem.

## Stack
- Python 3.11+ (this machine runs 3.14), standard library only, no new dependencies.
- Tests: pytest. Run everything with `python -m pytest -q`. Lines stay under 100 characters (`ruff` line-length 100).
- Package `autodev/`: `agents.py` (agent classes, `find_*` lookups), `cli.py` (argparse CLI), `runner.py` (the loop), `install.py` (NEW: installs planning commands, checks CLIs), `templates/` (files that autodev copies).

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
    - In Step 5 item 3, the commit list also names `.github/prompts/autodev-plan.prompt.md` and `.github/skills/autodev-plan/SKILL.md` (init creates them, and `autodev run` refuses a dirty working tree).
    - Step 5 item 4 ends with: `` Stuck tasks escalate to the GitHub Copilot CLI. Do not run `autodev run` yourself: the user starts it in a terminal, and nobody edits files while it runs.``
    - `claude/commands/autodev-plan.md` is NOT changed.
- REQ-006: new module `autodev/install.py`, part 1 (folders and file writing):
    - `TEMPLATES = Path(__file__).resolve().parent / "templates"`.
    - `claude_commands_dir() -> Path`: `Path(os.environ["CLAUDE_CONFIG_DIR"]) / "commands"` when that variable is set and non-empty, else `Path.home() / ".claude" / "commands"`.
    - `copilot_skills_dir() -> Path`: `Path(os.environ["COPILOT_HOME"]) / "skills"` when that variable is set and non-empty, else `Path.home() / ".copilot" / "skills"`.
    - `vscode_prompt_dirs() -> list[Path]`: when `AUTODEV_VSCODE_USER` is set and non-empty, `[Path(it) / "prompts"]` only. Otherwise a base folder by `sys.platform`: `"win32"` -> `Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")`; `"darwin"` -> `Path.home() / "Library" / "Application Support"`; anything else -> `Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")`. The result is `[base / "Code" / "User" / "prompts"]`, plus `base / "Code - Insiders" / "User" / "prompts"` when `base / "Code - Insiders" / "User"` is a directory.
    - `write_if_changed(data: bytes, dest: Path) -> str`: returns `"up to date"` when `dest` is a file with exactly `data` (and does not write it). Otherwise creates parent folders, writes `data`, and returns `"updated"` if `dest` existed before, else `"created"`.
    - `install_file(src: Path, dest: Path) -> str`: `write_if_changed(src.read_bytes(), dest)`.
- REQ-007: `autodev/install.py`, part 2 (the Copilot skill and installing everything):
    - `SKILL_FRONTMATTER = "---\nname: autodev-plan\ndescription: Turn a product idea or PRD into an autodev plan (SPEC.md, tasks.json, failing tests) that a small local model can execute unattended\ndisable-model-invocation: true\n---\n"`.
    - `SKILL_INPUT = "Input: the text the user typed after \`/autodev-plan\` (a product idea, or a path to a PRD). If there is none, ask the user what to build."`
    - `skill_text() -> str`: reads `TEMPLATES / "copilot-autodev-plan.prompt.md"` (`encoding="utf-8-sig"`), turns `"\r\n"` into `"\n"`, takes everything after the first `"\n---\n"` (the end of its frontmatter), replaces `Input: ${input:idea:Product idea, or path to a PRD}` with `SKILL_INPUT`, and returns `SKILL_FRONTMATTER + body`.
    - `install_planning_commands() -> list[tuple[str, Path]]` installs, in this order: `install_file(TEMPLATES / "claude-autodev-plan.md", claude_commands_dir() / "autodev-plan.md")`; `write_if_changed(skill_text().encode("utf-8"), copilot_skills_dir() / "autodev-plan" / "SKILL.md")`; then `install_file(TEMPLATES / "copilot-autodev-plan.prompt.md", d / "autodev-plan.prompt.md")` for each `d` in `vscode_prompt_dirs()`. For each one it prints `f"{status}: {dest}"` and returns the `(status, dest)` pairs in that order.
- REQ-008: `autodev.install.check_escalators() -> dict[str, str | None]` calls `agents.find_claude()` and `agents.find_copilot()` through the `autodev.agents` module (so tests can monkeypatch them). It returns `{"claude": path_or_None, "copilot": path_or_None}` (None when the lookup raised `FileNotFoundError`) and prints one line per CLI:
    - found: `f"found {name}: {path}"`
    - claude missing: `missing claude: install Claude Code (https://claude.ai/download) or set AUTODEV_CLAUDE`
    - copilot missing: `missing copilot: install it with 'winget install GitHub.Copilot' or 'npm install -g @github/copilot', run 'copilot login', or set AUTODEV_COPILOT`
    - when both are missing, a final line: `no escalator found; autodev run --no-escalate still works`
- REQ-009: `autodev setup` (`cmd_setup` in `cli.py`) first calls `install.install_planning_commands()` and then `install.check_escalators()`, on every platform, before Ollama. If installing raises `OSError`, it prints `setup failed: <error>` to stderr and returns 1. A new flag `autodev setup --skip-ollama` stops after those two steps and returns 0. Without the flag it then runs `ollama_setup.setup_ollama()` as before (`SetupError` -> `setup failed: ...` on stderr, return 1). Missing CLIs never make setup fail.
- REQ-010: `autodev init --copilot` also writes the project skill `<project>/.github/skills/autodev-plan/SKILL.md` with the text of `autodev.install.skill_text()` (UTF-8), creating folders, and prints `created <path>`. If that file already exists it is left alone and init prints `exists, left alone: <path>`. Plain `autodev init` creates no `.github` folder.
- REQ-011: the runner keeps every agent's output and logs why an escalation failed.
    - `runner.Outcome` gains `agent_tail: str = ""` and `exit_code: int = 0`. In `attempt()`, `agent_tail` is the last non-empty line of the agent's output, stripped, cut to 200 characters (`""` if there is none), and `exit_code` is the agent's exit code.
    - `attempt()` writes the agent's full output to `root / STATE_DIR / "prompts" / f"{task.id}.{agent.name}.out.txt"` (UTF-8, creating folders, overwriting).
    - When an escalation does not pass, `work_task` logs `f"  {escalator.name} exited {outcome.exit_code}: {outcome.agent_tail}"` and blocks the task with reason `f"escalation failed: {outcome.kind} {outcome.summary or outcome.agent_tail}"`.
    - Each `escalations.log` line gets one more tab-separated column at the end: `outcome.agent_tail`.
- REQ-012: an escalator that fails to run is not called again in the same run.
    - `RunOptions` gains `escalation_disabled: str = ""`.
    - When an escalation outcome has kind `"agent-error"` (non-zero exit and no changes), `work_task` sets `opts.escalation_disabled = f"{escalator.name} failed to run"` and logs `f"  no more escalations this run: {escalator.name} failed to run; see .autodev/state/prompts/{task.id}.{escalator.name}.out.txt"`.
    - Later tasks whose local attempts fail are blocked without escalating, with reason `f"local attempts failed; escalation disabled: {opts.escalation_disabled}"`. Other escalation failures (`failed`, `no-diff`, `timeout`) do not disable escalation.
- REQ-014: `autodev.ollama_setup` measures the model. New module constants `OLLAMA_URL = "http://127.0.0.1:11434"`, `EXPECTED_CONTEXT = 49152`, `SLOW_TOKENS_PER_SEC = 60`.
    - `_api(base_url: str, path: str, body: dict | None = None) -> dict`: `urllib.request` POST of `json.dumps(body)` (Content-Type `application/json`) when `body` is not None, else GET; timeout 600 s; returns the parsed JSON. (Tests replace it; it is never called for real in tests.)
    - `check_model(base_url: str = OLLAMA_URL, model: str = MODEL_NAME) -> dict`: calls `_api(base_url, "/api/generate", {"model": model, "prompt": <a short coding question>, "stream": False, "think": False, "options": {"num_predict": 128}})` twice (the first is a warm-up; only the second is measured), then `_api(base_url, "/api/ps")`. `tok_s = eval_count / (eval_duration / 1e9)` from the second response. In `ps["models"]`, the entry for the model is the one whose `name` or `model` equals `model` or `model + ":latest"`; if there is none, raise `SetupError(f"{model} is not loaded after a test run; check `ollama ps`")`. `gpu_share = size_vram / size` (1.0 when size is 0), `context = context_length`, `others` = the `name` of every other entry, in order. Returns `{"tok_s": tok_s, "gpu_share": gpu_share, "context": context, "others": others}`.
- REQ-015: `autodev.ollama_setup` explains the result.
    - `report_model(result: dict) -> list[str]`: first line `f"{MODEL_NAME}: {tok_s:.0f} tokens/s, {pct}% on GPU, context {context}"` with `pct = round(gpu_share * 100)`. Then, in this order, only when they apply:
        - `pct < 100`: `f"warning: {100 - pct}% of the model is on the CPU, which makes it several times slower. Close other programs that use the GPU (games, video, browsers with hardware acceleration, other models), then run `autodev doctor` again."`
        - `context != EXPECTED_CONTEXT`: `f"warning: context is {context}, expected 49152; run `autodev setup` to rebuild {MODEL_NAME}."`
        - `others`: `f"warning: other models are loaded at the same time ({', '.join(others)}) and share GPU memory; unload them with `ollama stop <name>`."`
        - `pct == 100 and tok_s < SLOW_TOKENS_PER_SEC`: `"note: below 60 tokens/s with the model fully on the GPU, the GPU itself is the limit (memory bandwidth); a 12 GB RTX 3080 runs this model at about 100-115 tokens/s."`
    - `gpu_info() -> str`: runs `subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader"], capture_output=True, text=True, check=False)`; from the first output line `name, total, used` returns `f"GPU: {name}, {total} total, {used} in use"`. If it raises `OSError` (`FileNotFoundError` included) or exits non-zero, returns `"GPU: nvidia-smi not found; without an NVIDIA GPU Ollama runs on the CPU and is much slower"`.
- REQ-016: the check is run by setup and by a new command.
    - `setup_ollama()`, after `configure_opencode(...)`: prints `gpu_info()`, then calls `check_model()` and prints each line of `report_model(result)`. If `check_model` raises `OSError` (includes `urllib.error.URLError`) or `SetupError`, it prints `f"warning: could not measure the model speed: {exc}; run `autodev doctor` later"` and setup still succeeds.
    - New command `autodev doctor` (`cmd_doctor` in `cli.py`, no `.autodev/` needed, like `init` and `setup`): prints `ollama_setup.gpu_info()`; calls `ollama_setup.check_model()` and prints `report_model(...)` lines, or on `OSError`/`SetupError` prints `f"autodev: model check failed: {exc}"`; then calls `install.check_escalators()`. Returns 0, or 1 when the model check failed. Call everything through the modules so tests can monkeypatch them.
- REQ-013: Docs.
    - README.md: the "Manual setup" list says that `autodev setup` installs `/autodev-plan` for both Claude Code and Copilot (a skill in `~/.copilot/skills` for the Copilot CLI and VS Code's Copilot harness, and a prompt file for VS Code Copilot Chat's Local harness), and mentions `autodev setup --skip-ollama`. It no longer tells the user to copy `claude/commands/autodev-plan.md` by hand. The config table has a row starting `` | `copilot_max_credits` | ``. The `## GitHub Copilot mode` section mentions `copilot_max_credits`, `winget install GitHub.Copilot`, and that a failed escalation's output is saved in `.autodev/state/prompts/<task>.copilot.out.txt`.
    - README.md also documents `autodev doctor` in the "Manual setup" list (what it reports, and that about 100-115 tokens/s is expected on a 12 GB RTX 3080).
    - setup-agent-instructions.md: has a step that checks `copilot --version` and installs the Copilot CLI with `winget install GitHub.Copilot` (or `npm install -g @github/copilot`) and `copilot login`. The old manual planning-command step (download from `raw.githubusercontent.com` or copy) is replaced by: `autodev setup` installs it. The string `raw.githubusercontent.com` no longer appears. The final verification step runs `autodev doctor`.

## Non-goals
- No `autodev init --claude` flag; the Claude planning command stays unchanged.
- No Copilot cost tracking: `cost_usd` stays 0.0, and `--usage-output-file` is not used.
- No preflight call to the escalator before the run (it would spend a request); REQ-012 limits the damage instead.
- No change to the local agent's OpenCode settings, the Modelfile template or the `OLLAMA_*` values (measured: they are right). `ollama_setup.py` only gains the check functions of REQ-014..016. No change to `prompts.py`, `loopguard.py`, `tasks.py` or `gitops.py`.
- No automatic tuning (picking `num_ctx` by VRAM, restarting Ollama): the check reports, the user acts.
- Don't install the Claude or Copilot CLIs from Python. `check_escalators` only reports.
- Don't remove `claude/commands/autodev-plan.md` or the project-level `.github/prompts` copy made by `init --copilot`.
- No separate skill template file: the skill is generated from the prompt template by `skill_text()`, so the two never drift.

## Conventions
- Keep the existing style: `from __future__ import annotations`, type hints, `# fmt: skip` on long command lists.
- In `cli.py`, import agent classes and `autodev.install` inside functions (as `cmd_run` does) so `import autodev.cli` stays cheap. Call `install.x()` / `ollama_setup.x()` through the module so tests can monkeypatch them.
- Messages are plain strings exactly as written above; tests match them literally.
- Tests never call the real `claude`, `copilot`, `opencode` or `ollama`, and never write to the real home folder. They set `AUTODEV_CLAUDE`, `AUTODEV_COPILOT`, `AUTODEV_OPENCODE`, `CLAUDE_CONFIG_DIR`, `COPILOT_HOME`, `AUTODEV_VSCODE_USER`, `APPDATA` and `LOCALAPPDATA` to temporary paths.

## Definition of usable
The product is usable when all of these pass (this is `final_verify` in tasks.json):
1. `python -m pytest -q`: the whole suite, old Copilot-mode tests included.
2. `python -m pytest -q tests/test_setup_e2e.py`: with `CLAUDE_CONFIG_DIR`, `COPILOT_HOME` and `AUTODEV_VSCODE_USER` pointed at temporary folders and fake CLIs, `autodev setup --skip-ollama` (through `autodev.cli.main`) installs the Claude command, the Copilot skill and the VS Code prompt, and reports both CLIs as found. A second run reports `up to date`. Then `autodev init --copilot` in a fresh project sets `"escalator": "copilot"` and writes the project skill, and `make_escalator` builds a `CopilotAgent` whose command has `--silent` and `--no-ask-user`.
3. `python -m pytest -q tests/test_copilot_e2e.py tests/test_copilot_failure_e2e.py`: `autodev run` escalates a stuck task to a fake Copilot CLI and the task ends `done`. And when the fake Copilot exits 1 with `Execution failed: You are not logged in.`, PROGRESS.md shows that line, Copilot is called only once, and the second independent task is blocked with `escalation disabled: copilot failed to run`.
4. `python -m pytest -q tests/test_model_check.py tests/test_doctor.py`: `autodev doctor` and the end of `autodev setup` print the GPU, the measured tokens/s, the GPU share and the context, with a warning for CPU offload, a wrong context and other loaded models (fake Ollama API).
