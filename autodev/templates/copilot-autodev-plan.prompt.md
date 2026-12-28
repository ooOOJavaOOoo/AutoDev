---
name: autodev-plan
description: Turn a product idea or PRD into an autodev plan (SPEC.md, tasks.json, failing tests) that a small local model can execute unattended
agent: agent
---

You are planning work that will be executed **unattended by a small local model (Qwen3.5 9B, 48k context)** through the `autodev` runner. You will only be called again if it gets stuck. Your plan is the most important input to that run. Spend effort here so the run doesn't need you later.

Input: ${input:idea:Product idea, or path to a PRD}

## Step 1: Understand the product
- If the input names files (PRD, ARCHITECTURE, ADRs, AGENTS.md, CLAUDE.md), read them. Also read the existing code layout and test setup if the repo isn't empty.
- If something essential is ambiguous and a wrong guess would waste the run, ask the user up to 3 short questions. Otherwise choose sensible defaults and record them under "Conventions".

## Step 2: Write `.autodev/SPEC.md`
Use the existing template. First run `autodev init --copilot` in the terminal, even if `.autodev/` exists: it keeps SPEC.md, tasks.json and your other settings, and sets `"escalator": "copilot"` so stuck tasks escalate to the GitHub Copilot CLI. Include:
- Testable requirements with stable IDs (`REQ-001`…). Each one is a behaviour a test can check.
- Non-goals, so the agent doesn't over-build.
- Conventions a small model would otherwise guess: file layout, naming, error format, how to run tests.
- **Definition of usable:** the exact commands that prove the product works end to end, for example an E2E smoke test that starts the app and exercises the main user flow.

## Step 3: Write the tests first (the contract)
For every task, write the test the local model has to make pass, and commit it before the run starts.
- Tests must be deterministic, fast, and offline. Use no network; mock external services.
- Assertions must say exactly what's expected, with clear names and messages. The test output is the main feedback the small model gets.
- Add one E2E smoke test file that covers the Definition of usable.
- Tests must currently **fail**, because the code doesn't exist yet.

## Step 4: Write `.autodev/tasks.json`
Rules for each task. These are what make a 9B model succeed:
- **Small:** about 30–150 lines of change, 1–3 files in `files`. Split anything bigger.
- **Self-contained:** `instructions` are 2–10 lines and name the functions, classes, signatures, routes, and status codes involved. Don't write "as discussed" or "see above".
- **`files`:** the only paths it may create or edit. Globs are allowed. Edits anywhere else are reverted automatically.
- **`context`:** read-only files it needs to see (its test, the interfaces it calls). Keep this list short.
- **`verify`:** a single shell command, normally `python -m pytest -q <its test file>`, optionally `&& ruff check <files>`. PowerShell runs it on Windows.
- **`deps`:** list real dependencies only, so independent work can continue when a task gets blocked.
- **`requirements`:** the REQ IDs it covers.
- Order the tasks like this:
  1. Scaffold: package layout, dependency install, pytest config, a trivial passing test.
  2. Models and schemas.
  3. Core logic.
  4. API or CLI surface.
  5. Integration.
  6. A final E2E task whose `verify` is the smoke test.
- Set `final_verify` to the full suite plus the smoke test.

## Step 5: Self-check, then hand off
1. Run `autodev plan-check --run-verify` and fix every PROBLEM. Every REQ must be covered, every task's verify must fail, there must be no cycles, and the Definition of usable must be present.
2. Read the plan once more as if you were a weak model seeing only one task at a time, with no memory of the others. Rewrite any task that needs information it doesn't contain.
3. Commit `.autodev/SPEC.md`, `.autodev/tasks.json`, `.autodev/config.json`, `.autodev/.gitignore`, `.github/prompts/autodev-plan.prompt.md`, `.github/skills/autodev-plan/SKILL.md`, and the tests (`chore: autodev plan for <scope>`).
4. Tell the user how many tasks there are, the expected order, any risky tasks, and the command to start: `autodev run` (optionally `--max-escalations N`). Stuck tasks escalate to the GitHub Copilot CLI. Do not run `autodev run` yourself: the user starts it in a terminal, and nobody edits files while it runs.
