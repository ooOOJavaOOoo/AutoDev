# autodev

autodev lets your local model (Qwen3.5 9B on Ollama, run through OpenCode) build software unattended. Claude is used for two things only: **planning** at the start, and **rescuing stuck tasks**, with a cap on how often that happens. GitHub Copilot can do both jobs instead; see [GitHub Copilot mode](#github-copilot-mode).

```
 Claude (once)                local model (loop)                     Claude (rare, capped)
 /autodev-plan  ──►  tasks.json + failing tests  ──►  autodev run  ──►  escalate stuck task
   SPEC.md                                        │  fresh context per attempt
                                                  │  verify command = pass/fail
                                                  │  loop guard + git reset
                                                  ▼
                                    one commit per task, REPORT.md
```

## Why this works when "just let it run" doesn't
A 9B model loses track during long, open-ended sessions: the context fills up, the instructions get truncated, and it starts repeating itself. autodev keeps it on short, well-defined tasks:

- **Small tasks with a test as the contract.** Each task is roughly 30–150 lines, and Claude writes its failing test up front.
- **Fresh context on every attempt.** The prompt holds only the task, its files, the relevant spec lines, and the last error.
- **Loop guard.** If the same normalized error appears twice, or two attempts produce no diff, the runner stops retrying. Edits outside the task's `files` are reverted automatically.
- **Git checkpoints.** A failed attempt is rolled back completely, and every task that passes is committed.
- **Escalation.** After `max_local_attempts` (default 3), `claude -p` gets the same task plus the history of failed attempts. Each call has a hard `--max-budget-usd` limit, and there's a per-run cap (`max_escalations`).
- **Blocked tasks don't stop the run.** Their dependents are marked blocked too, and independent tasks keep going.

## One-time machine setup (Windows)

### Quick setup: Use the setup agent
Copy the contents of [setup-agent-instructions.md](setup-agent-instructions.md) and paste it into OpenCode or Claude Code. The agent will install everything automatically, including Python, Ollama, and all dependencies.

### Manual setup
If you prefer to set up manually:

1. Install autodev from GitHub (it is not on PyPI; this needs Git): `pip install --upgrade "git+https://github.com/ooOOJavaOOoo/AutoDev.git"`. From a checkout, use `pip install -e C:\source\autodev` instead.
2. Run `autodev setup`. This installs Ollama if needed, saves the recommended user-level Ollama settings, pulls `qwen3.5:9b`, and creates the `qwen3.5:9b-fast` model with a 49,152-token context. It also configures the OpenCode `ollama/agent` model and installs the bundled autodev agent file without replacing an existing one.
   The model download needs several gigabytes of disk space. On the documented 12 GB GPU setup, `ollama ps` should show the model fully on GPU with a context of `49152`. If Ollama was already running during setup, restart it to apply the updated environment.
3. **`opencode` on PATH.** `~/.local/bin/opencode.cmd` wraps the CLI bundled with OpenCode Desktop (`%LOCALAPPDATA%\Programs\ai.opencode.desktop\resources\opencode-cli.exe`). autodev calls that exe directly. You can override it with `AUTODEV_OPENCODE`.
4. **Claude CLI.** autodev uses `claude` from PATH, or the newest one bundled with Claude Desktop. You can override it with `AUTODEV_CLAUDE`.
5. **Install the planning command for both chats:** run `autodev setup`, which installs `/autodev-plan` for Claude Code (`~/.claude/commands/autodev-plan.md`) and VS Code Copilot Chat (the VS Code user `prompts` folder), updates them when autodev changes, and a Copilot skill in `~/.copilot/skills/autodev-plan/SKILL.md` (used by the Copilot CLI and by VS Code's Copilot harness, which ignores prompt files). Run `autodev setup --skip-ollama` to do only that part.
6. **Check with `autodev doctor`:** it prints the GPU, the local model's measured tokens/s, how much of it is on the GPU, its context, other loaded models and the escalator CLIs, with a warning for each problem; about 100-115 tokens/s is expected on a 12 GB RTX 3080.

### Updating
```powershell
pip install --upgrade "git+https://github.com/ooOOJavaOOoo/AutoDev.git"   # or, in a checkout: git pull; pip install -e .
autodev setup                    # refreshes /autodev-plan for Claude and Copilot, rebuilds the model, checks speed
autodev doctor                   # any time: GPU, model speed, escalator CLIs
```
In projects that use Copilot, run `autodev init --copilot` again to add the project skill (`.github/skills/autodev-plan/SKILL.md`), then commit it.

## Using it on a project
```powershell
cd C:\source\myproject          # must be a git repo with a clean working tree
autodev init                    # creates .autodev/ (SPEC.md, tasks.json, config.json)
```
1. **Plan (Claude Code).** In the project, run `/autodev-plan <idea or path to PRD>`. Claude writes `SPEC.md`, `tasks.json`, and the failing tests. It then runs `autodev plan-check --run-verify` and commits the plan.
2. **Run (local, unattended):**
   ```powershell
   autodev run                       # uses .autodev/config.json
   autodev run --max-escalations 0   # local only, zero Claude spend
   autodev run --only T004           # a single task
   ```
3. **Check results.**
   - `autodev status`, or open `.autodev/state/REPORT.md`.
   - `.autodev/state/PROGRESS.md` has the live log.
   - `.autodev/state/escalations.log` has the Claude calls and their cost.
4. **Blocked tasks.** Make them smaller or clearer in `tasks.json` (or ask Claude to split them), then run `autodev reset-task blocked` and `autodev run` again. The run picks up where it left off.

Work happens on a branch named `autodev/run-<timestamp>`, with one commit per task. Review it and merge it like any other PR.

## Configuration (`.autodev/config.json`)
| key | default | meaning |
|---|---|---|
| `local_model` | `ollama/agent` | OpenCode model id for the local agent |
| `local_agent` | `autodev` | OpenCode agent (step cap 40, no web, no history-changing git commands) |
| `escalator` | `claude` | who rescues stuck tasks: `claude` (Claude Code CLI) or `copilot` (GitHub Copilot CLI) |
| `copilot_model` | `""` | model passed to `copilot --model`; empty uses Copilot's default |
| `copilot_max_credits` | 0 | per-call cap passed to `copilot --max-ai-credits`; 0 means no cap |
| `max_escalations` | 5 | escalation calls (Claude or Copilot) allowed per run |
| `claude_model` | `sonnet` | model used for escalations |
| `claude_budget_usd` | 1.0 | hard dollar cap per escalation call |
| `local_timeout` | 900 | seconds per local attempt |
| `verify_timeout` | 600 | seconds per verify command |
| `shell_allow` | python, pytest, ruff, mypy, … | commands the escalator may run during an escalation |

## GitHub Copilot mode

Install the GitHub Copilot CLI (`winget install GitHub.Copilot` or `npm install -g @github/copilot`) and log in once. autodev finds `copilot` on PATH, or set `AUTODEV_COPILOT` to its path. Run `autodev init --copilot` to install `.github/prompts/autodev-plan.prompt.md` (run `/autodev-plan` in VS Code Copilot Chat to plan) and set `"escalator": "copilot"` in `.autodev/config.json`. This works in projects that ran `autodev init` before: the existing config keeps its other settings, and `SPEC.md` and `tasks.json` are left alone. Commit the changed files before `autodev run`. To use Copilot for a single run without changing the config, use `autodev run --escalator copilot`. Copilot reports no dollar cost; `max_escalations` caps the number of calls and `copilot_max_credits` caps each one. When an escalation fails, its reason is shown in PROGRESS.md and the full output is saved in `.autodev/state/prompts/<task>.copilot.out.txt`, and a Copilot CLI that fails to run (not logged in, unknown model) is not called again in that run. `claude_timeout` is the timeout for either escalator.

**Only one of the two installed?** Plain `autodev init` picks the escalator for a new project: Claude when the Claude Code CLI is found, otherwise Copilot when the Copilot CLI is found. If a project's escalator is not installed, `autodev run` stops before it starts and says what to do: `autodev run --escalator <the other one>`, `autodev init --copilot` (or `"escalator": "claude"` in `.autodev/config.json`) to switch the project, or `autodev run --no-escalate` for the local model only. It never switches tools on its own.

## Writing good tasks (what makes the 9B model succeed)
- 1–3 files per task. List them exactly; globs are allowed.
- The instructions name the functions, signatures, routes, and error messages involved. Don't make the model guess.
- Put the test and any interfaces the task calls in `context`.
- Use assertion messages that say what was expected versus what happened. The test output is the model's main feedback.
- `verify` must fail before the task and pass after it. `plan-check --run-verify` checks this.

## Development
`python -m pytest -q` runs the harness tests. They use fake agents against temporary git repos and cover:
- the success path,
- loop detection,
- escalation,
- the escalation cap,
- propagation of blocked tasks,
- reverting out-of-scope edits,
- refusing to start on a dirty working tree,
- resuming a run.
