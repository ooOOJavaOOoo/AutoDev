# autodev

autodev lets your local model (Qwen3.5 9B on Ollama, run through OpenCode) build software unattended. Claude is used for two things only: **planning** at the start, and **rescuing stuck tasks**, with a cap on how often that happens.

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

## One-time machine setup (already done on this PC)
1. **Agent model.** Lower temperature and a 48k context:
   `ollama create qwen3.5-agent -f ollama/Modelfile.qwen3.5-agent`
2. **Ollama environment variables** (User scope), then restart Ollama:
   - `OLLAMA_FLASH_ATTENTION=1`
   - `OLLAMA_KV_CACHE_TYPE=q8_0`
   - `OLLAMA_CONTEXT_LENGTH=49152`
   - `OLLAMA_KEEP_ALIVE=30m`

   Afterwards, `ollama ps` must show `100% GPU` with a context of `49152`.
3. **OpenCode.** Add the model to `~/.config/opencode/opencode.json` under `providers.ollama.models`:
   `"agent": {"modelID": "qwen3.5-agent", "limit": {"context": 49152, "output": 8192}}`
   Then copy `opencode/agents/autodev.md` to `~/.config/opencode/agents/`.
4. **`opencode` on PATH.** `~/.local/bin/opencode.cmd` wraps the CLI bundled with OpenCode Desktop (`%LOCALAPPDATA%\Programs\ai.opencode.desktop\resources\opencode-cli.exe`). autodev calls that exe directly. You can override it with `AUTODEV_OPENCODE`.
5. **Claude CLI.** autodev uses `claude` from PATH, or the newest one bundled with Claude Desktop. You can override it with `AUTODEV_CLAUDE`.
6. **Install autodev:** `pip install -e C:\source\autodev`
7. **Install the planning command:** copy `claude/commands/autodev-plan.md` to `~/.claude/commands/`.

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
| `max_escalations` | 5 | Claude calls allowed per run |
| `claude_model` | `sonnet` | model used for escalations |
| `claude_budget_usd` | 1.0 | hard dollar cap per escalation call |
| `local_timeout` | 900 | seconds per local attempt |
| `verify_timeout` | 600 | seconds per verify command |
| `shell_allow` | python, pytest, ruff, mypy, … | commands Claude may run during an escalation |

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
