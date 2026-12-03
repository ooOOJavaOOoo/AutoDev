# SPEC: <product name>

## Goal
<One paragraph: who it is for and what they can do when it is finished.>

## Stack
- Language/runtime: <e.g. Python 3.12>
- Frameworks: <e.g. FastAPI, SQLAlchemy 2, pytest>
- How to run tests: <e.g. `python -m pytest -q`>

## Requirements
Each requirement has a stable ID. Every ID must be covered by at least one task in tasks.json.
- REQ-001: <testable behaviour>
- REQ-002: <testable behaviour>

## Non-goals
- <things the agent must NOT build>

## Conventions
- <naming, layout, error format, anything a small model would otherwise guess>

## Definition of usable
The product is usable when all of these pass. This is `final_verify` in tasks.json.
1. `<command>`: <what it proves>
2. `<command>`: <end-to-end smoke test>
