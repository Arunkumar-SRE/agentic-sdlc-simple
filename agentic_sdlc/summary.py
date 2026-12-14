"""Writes the human-facing reports: the requirement analysis and the final engineering summary."""

from __future__ import annotations

from .models import RunContext, Task, TaskStatus

ICON = {TaskStatus.DONE: "done", TaskStatus.FAILED: "FAILED", TaskStatus.BLOCKED: "BLOCKED (needs human)",
        TaskStatus.SKIPPED: "skipped", TaskStatus.PENDING: "not run", TaskStatus.RUNNING: "running"}


def write_requirement_analysis(ctx: RunContext) -> None:
    req = ctx.requirement
    lines = ["# Requirement analysis", "", f"**Request:** {req.raw_text}", "",
             f"**Scenario:** {req.scenario.value}  ", f"**Domain:** {req.domain or 'unknown'}", "",
             "## Normalized problem", req.problem_statement or "-", ""]
    if req.functional:
        lines += ["## Functional requirements", *[f"- {f}" for f in req.functional], ""]
    if req.non_functional:
        lines += ["## Non-functional requirements", *[f"- {f}" for f in req.non_functional], ""]
    if req.ambiguities:
        lines += ["## Ambiguities", "| Topic | Question | Default assumption | Risk |", "|---|---|---|---|"]
        lines += [f"| {a.topic} | {a.question} | {a.default_assumption} | {a.risk} |" for a in req.ambiguities]
        lines += ["", "Low-risk gaps are assumed and recorded; high-risk gaps stop the run for a human answer.", ""]
    if req.out_of_scope:
        lines += ["## Out of scope", *[f"- {o}" for o in req.out_of_scope], ""]
    path = ctx.output_dir / "docs" / "REQUIREMENT_ANALYSIS.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _mermaid(tasks: list[Task]) -> list[str]:
    lines = ["```mermaid", "graph LR"]
    for t in tasks:
        label = f"{t.id}<br/>{t.agent}" + ("<br/>HUMAN GATE" if t.needs_approval else "")
        lines.append(f'  {t.id}["{label}"]')
        lines += [f"  {d} --> {t.id}" for d in t.depends_on]
    lines.append("```")
    return lines


def write_summary(ctx: RunContext, tasks: list[Task]) -> None:
    req = ctx.requirement
    outcome = ctx.read("outcome")
    approvals = ctx.read("approvals", {})
    repairs = [e for e in ctx.events if e["event"] == "repair_started"]
    retries = [e for e in ctx.events if e["event"] == "task_retry"]

    lines = ["# Engineering summary", "",
             f"**Request:** {req.raw_text}  ",
             f"**Scenario:** {req.scenario.value} | **Outcome:** {outcome} | **Run time:** {ctx.read('elapsed_s')} s",
             ""]

    if outcome == "needs_human":
        blocked = [t for t in tasks if t.status == TaskStatus.BLOCKED]
        lines += ["> **Waiting for a human.** " + "; ".join(f"{t.id}: {t.error}" for t in blocked), ""]

    lines += ["## 1. Implementation plan and rationale", "",
              f"Problem: {req.problem_statement}", "",
              "The planner turned the requirement into this task graph. Tasks with no path between them "
              "ran in parallel; each arrow is a dependency.", ""]
    lines += _mermaid(tasks)
    lines += ["", "| Task | Agent | Wave | Status | Attempts | Seconds |", "|---|---|---|---|---|---|"]
    lines += [f"| {t.id} | {t.agent} | {t.wave or '-'} | {ICON[t.status]} | {t.attempts} | {'-' if t.duration_s is None else f'{t.duration_s:.2f}'} |"
              for t in tasks]
    lines += ["", "Control points in this run:"]
    lines += [f"- Human gate `{g}`: {by}" for g, by in approvals.items() if not g.startswith("_")] or ["- none reached"]
    lines += [f"- Repair round {e['round']}: validator sent {e['rerun']} back with "
              f"{len(e['feedback'])} finding(s), e.g. `{e['feedback'][0]}`" for e in repairs]
    lines += [f"- Retry of `{e['task']}` after: {e['error']}" for e in retries]

    lines += ["", "## 2. Generated artifacts", "", "| File | Kind | Produced by |", "|---|---|---|"]
    lines += [f"| `{a.path}` | {a.kind} | {a.produced_by} |"
              for a in sorted(ctx.artifacts, key=lambda a: a.path) if a.kind != "source"]
    lines += ["| `docs/REQUIREMENT_ANALYSIS.md` | doc | requirement |",
              "| `plan.json`, `run_log.jsonl` | trace | orchestrator |"]

    lines += ["", "## 3. Risks, trade-offs and validation", ""]
    risks = ctx.read("risks")
    if risks:
        lines += ["| Risk | Severity | Mitigation |", "|---|---|---|"]
        lines += [f"| {r} | {s} | {m} |" for r, s, m in risks]
        lines += ["", "Trade-offs:", *[f"- {t}" for t in ctx.read("tradeoffs", [])]]
    checks = ctx.read("validation", {}).get("checks", [])
    if checks:
        lines += ["", "Validation results:"]
        lines += [f"- {n}: {'PASS' if ok else 'FAIL'} ({d})" for n, ok, d in checks]
    if not risks and not checks:
        lines += ["Not reached in this run."]

    lines += ["", "## 4. Assumptions and limitations", ""]
    lines += [f"- Assumed: {a}" for a in req.assumptions] or ["- No assumptions were needed."]
    lines += [
        f"- Model mode: {ctx.read('llm_name', 'offline')}. Offline mode uses readable rules and replays the reference "
        "URL shortener, so the run is repeatable with no API key, but it only knows this one domain.",
        "- The service is a prototype: SQLite, no login, rate limiter and metrics kept in memory per process.",
        "- Brownfield edits use exact-match anchors; if the code changed, the agent stops instead of guessing.",
    ]
    (ctx.output_dir / "ENGINEERING_SUMMARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
