# How it works (one page)

## The idea

A requirement goes through the same steps a good engineering team follows: understand it, plan
it, design it, build it, test it, review it, and ship it only with a human's sign-off. Each step is
done by a small, single-purpose **agent**. An **orchestrator** decides what runs when, what to do
when something fails, and when to stop and ask a person.

```
 requirement
     |
     v
 1. UNDERSTAND   RequirementAgent: greenfield, brownfield or ambiguous? what is unclear?
     |               unclear in a way that matters -> write the questions and STOP
     v
 2. PLAN         PlannerAgent: a task graph (each task lists the tasks it waits for)
     |
     v
 [HUMAN GATE: approve the plan]
     |
     v
 3. EXECUTE      tasks run in "waves": everything whose inputs are ready runs together
     |               design -> contract -> { code | tests } -> validate -> review
     |               docs run alongside code and tests
     v
 4. CHECK        ValidatorAgent really runs the tests and compares the API to the contract
     |               failed -> send the findings back to the code step (at most 2 repair rounds)
     v
 [HUMAN GATE: approve the release]
     |
     v
 5. REPORT       ENGINEERING_SUMMARY.md, plan.json, run_log.jsonl
```

## The agents

| Agent | Job | Writes |
|---|---|---|
| Requirement | Detects the scenario, rewrites the request as a clear problem, lists open questions and marks the ones that block | `docs/REQUIREMENT_ANALYSIS.md` |
| Planner | Turns the requirement into a task graph with dependencies | `plan.json` |
| Codebase (change requests only) | Reads the existing code with Python's own parser: modules, routes, tables; then finds what the change touches, down to the database table | `docs/CODEBASE_MAP.md`, `docs/IMPACT_ANALYSIS.md` |
| Architect | Design and API contract (or, for a change, the change design and API delta) | `docs/DESIGN.md`, `api/contract.json` |
| Codegen | Writes the service, or applies the change to a copy of the repo | `project/`, `docs/PATCH.diff` |
| Testgen | Tests written from the contract, not from the code, so they catch code bugs | `project/tests/` |
| Validator | Compiles, scans for risky code, runs the tests in a locked-down process, checks the served API against the contract | `docs/VALIDATION_REPORT.md` |
| Reviewer / Docwriter / Clarifier | Risks and trade-offs; README or change notes; questions for the requester | `docs/` |

Agents never call each other. They share one notebook (`RunContext`): each agent reads what it
needs and publishes what it produced. That keeps every agent small and easy to test alone.

## How control and safety work

| Control | What it does |
|---|---|
| Human gates | A person approves the plan and the release. `--auto-approve` exists for demos and CI |
| Stop on real doubt | Blocking questions stop the run before any code is written (scenarios 3 and 5) |
| Retries | An ordinary error is retried with a short back-off, within each task's limit |
| Repair loop | A failed check sends the exact failing tests back to the code step; at most 2 rounds (scenario 4) |
| Contained failure | If a task fails or is blocked, everything after it is skipped, never run on bad input |
| Sandbox | Agents can only write inside the run folder, with size and file-count limits |
| Code scan | Generated code is checked for `eval`, `exec`, shell calls, hard-coded secrets and `DROP TABLE` |
| Locked-down test run | Tests run in a separate process with a minimal environment and an in-memory database |
| Original code untouched | A change is made on a copy; if the code changed since analysis, it stops and asks |
| Full audit trail | Every task, wave, retry, repair and approval is logged in `run_log.jsonl` |

## Key decisions

- **Checked by running, not by trusting a model.** Results count only if the tests pass and the API
  matches the contract.
- **A small hand-written orchestrator** instead of a framework (LangGraph, CrewAI): every control
  path is visible in one file of about 250 lines. A production version would move to a durable
  workflow engine with checkpoints.
- **Offline by default.** Anyone can run it with no key and get the same answer. Claude
  (`--llm claude`) plugs in behind the same interface; its answers are checked against a fixed
  shape and fall back to the built-in rules if they don't fit.
- **URL shortener design:** random 7-character codes with a UNIQUE constraint (no coordination
  between servers), 302 redirects so analytics stay accurate, click logging that can never break
  a redirect, and golden signals with SLOs built in.

## What changed from the first version

The first version worked but was heavy: a YAML workflow file, an engine registry, prompt
templates, budgets and caches, about 5,300 lines of code. This version keeps every feature the
assignment asks for and the same URL shortener, but:

- the workflow framework went from about 3,400 lines to about 1,700, in plain Python with comments;
- the plan is ordinary Python in `agents/planner.py`, not a YAML file;
- one command, `python -m agentic_sdlc demo`, runs all five scenarios and checks each outcome;
- tests went from 76 framework tests to 16 that each check one behaviour a reviewer cares about,
  plus the service's own 12;
- a change request the system can't make still gets a full impact analysis before it stops.
