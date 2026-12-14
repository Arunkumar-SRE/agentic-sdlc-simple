"""
Orchestrator: runs the plan under controlled autonomy.

How a run works
  1. Understand   RequirementAgent normalizes the request and finds ambiguities.
  2. Plan         PlannerAgent builds a task graph (DAG).
  3. Gate         a human approves the plan (or the run stops).
  4. Execute      tasks run in "waves": every task whose dependencies are done
                  runs now, in parallel with the others that are ready.
  5. Recover      * an ordinary error is retried (per-task retry budget)
                  * a validation failure sends work back to the step that can
                    fix it (repair loop, bounded by --max-repairs)
                  * a guardrail violation or "needs a human" stops that branch
                  * anything downstream of a stopped task is skipped, never run
  6. Gate         a human approves the release.
  7. Report       ENGINEERING_SUMMARY.md, plan.json and run_log.jsonl.
"""

from __future__ import annotations

import json
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .agents import AGENT_CLASSES, PlannerAgent, RequirementAgent
from .agents.base import NeedsHuman, RepairNeeded
from .guardrails import GuardrailViolation
from .llm import LLM, OfflineLLM
from .models import RunContext, Scenario, Task, TaskStatus
from .summary import write_requirement_analysis, write_summary

RUN_MARKER = ".agentic_run"   # only folders carrying this marker may be wiped and reused
MAX_WAVES = 50                # hard stop against runaway loops


class Approver:
    """Human-in-the-loop decisions. Modes: interactive, auto (policy), reject."""

    def __init__(self, mode: str = "interactive") -> None:
        self.mode = mode

    def approve(self, gate: str, summary: str) -> tuple[bool, str]:
        if self.mode == "auto":
            return True, "auto-approved by policy flag --auto-approve"
        if self.mode == "reject":
            return False, "rejected by policy"
        if not sys.stdin.isatty():
            return False, "no human available (non-interactive) - stopped at gate"
        print(f"\n=== HUMAN APPROVAL: {gate} ===\n{summary}")
        answer = input("Approve? [y/N] ").strip().lower()
        return answer in ("y", "yes"), "approved by human" if answer in ("y", "yes") else "rejected by human"


class Orchestrator:
    def __init__(self, llm: LLM | None = None, approver: Approver | None = None,
                 max_workers: int = 4, max_repairs: int = 2, verbose: bool = True) -> None:
        self.llm = llm or OfflineLLM()
        self.approver = approver or Approver("interactive")
        self.max_workers = max_workers
        self.max_repairs = max_repairs
        self.verbose = verbose
        self.agents = {name: cls(self.llm) for name, cls in AGENT_CLASSES.items()}

    # ------------------------------------------------------------------
    def run(self, requirement_text: str, output_dir: Path, repo_dir: Path | None = None,
            inject_fault: bool = False) -> RunContext:
        output_dir = self._prepare_output(output_dir)
        started = time.time()

        # 1. understand
        requirement = RequirementAgent(self.llm).analyze(requirement_text)
        ctx = RunContext(requirement=requirement, output_dir=output_dir, repo_dir=repo_dir)
        ctx.publish("_written", set())
        ctx.publish("inject_fault", inject_fault)
        ctx.publish("approvals", {})
        ctx.publish("llm_name", self.llm.name)
        ctx.log("requirement_analyzed", scenario=requirement.scenario.value, domain=requirement.domain,
                ambiguities=len(requirement.ambiguities), blocking=len(requirement.blocking_ambiguities))
        self._say(f"Requirement understood: scenario={requirement.scenario.value}, domain={requirement.domain}, "
                  f"{len(requirement.ambiguities)} ambiguities ({len(requirement.blocking_ambiguities)} blocking)")
        write_requirement_analysis(ctx)

        # 2. plan
        tasks = PlannerAgent(self.llm).plan(requirement)
        ctx.publish("tasks", tasks)
        ctx.log("plan_created", tasks=[t.id for t in tasks])
        self._say("Plan: " + ", ".join(t.id for t in tasks))

        # 3. plan approval (a clarification-only plan writes nothing risky, so it needs none)
        if requirement.scenario != Scenario.AMBIGUOUS and not requirement.blocking_ambiguities:
            ok, by = self.approver.approve("plan", self._plan_text(ctx, tasks))
            ctx.read("approvals")["plan"] = by
            ctx.log("gate", gate="plan", approved=ok, by=by)
            self._say(f"Gate 'plan': {'APPROVED' if ok else 'STOPPED'} ({by})")
            if not ok:
                for t in tasks:
                    t.status = TaskStatus.SKIPPED
                return self._finish(ctx, tasks, started)

        # 4-6. execute
        self._execute(ctx, tasks)
        return self._finish(ctx, tasks, started)

    # ------------------------------------------------------------------
    def _execute(self, ctx: RunContext, tasks: list[Task]) -> None:
        by_id = {t.id: t for t in tasks}
        repairs = 0
        wave = 0
        while wave < MAX_WAVES:
            # anything downstream of a failed/blocked/skipped task can never run
            for t in tasks:
                if t.status == TaskStatus.PENDING and any(
                        by_id[d].status in (TaskStatus.FAILED, TaskStatus.BLOCKED, TaskStatus.SKIPPED)
                        for d in t.depends_on):
                    t.status = TaskStatus.SKIPPED
                    ctx.log("task_skipped", task=t.id, reason="upstream did not complete")

            ready = [t for t in tasks if t.status == TaskStatus.PENDING
                     and all(by_id[d].status == TaskStatus.DONE for d in t.depends_on)]
            if not ready:
                break
            wave += 1

            # human gates sit in front of specific tasks
            runnable = []
            for t in ready:
                if t.needs_approval:
                    ok, by = self.approver.approve(t.id, self._release_text(ctx))
                    ctx.read("approvals")[t.id] = by
                    ctx.log("gate", gate=t.id, approved=ok, by=by)
                    self._say(f"Gate '{t.id}': {'APPROVED' if ok else 'STOPPED'} ({by})")
                    if not ok:
                        t.status = TaskStatus.BLOCKED
                        t.error = by
                        continue
                runnable.append(t)

            self._say(f"Wave {wave}: " + " | ".join(t.id for t in runnable))
            with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
                futures = {t.id: pool.submit(self._run_task, ctx, t, wave) for t in runnable}
                outcomes = {tid: f.result() for tid, f in futures.items()}

            for tid, exc in outcomes.items():
                task = by_id[tid]
                if exc is None:
                    continue
                if isinstance(exc, RepairNeeded) and repairs < self.max_repairs:
                    repairs += 1
                    self._say(f"  repair {repairs}/{self.max_repairs}: {exc} -> re-running {exc.repair_tasks}")
                    ctx.log("repair_started", round=repairs, by=tid, rerun=exc.repair_tasks,
                            feedback=exc.feedback[:10])
                    for rid in exc.repair_tasks:
                        by_id[rid].status = TaskStatus.PENDING
                    task.status = TaskStatus.PENDING
                elif isinstance(exc, (NeedsHuman, RepairNeeded)):
                    task.status = TaskStatus.BLOCKED if isinstance(exc, NeedsHuman) else TaskStatus.FAILED
                    task.error = str(exc)
                elif isinstance(exc, GuardrailViolation) or task.attempts >= task.max_attempts:
                    task.status = TaskStatus.FAILED
                    task.error = f"{exc.__class__.__name__}: {exc}"
                else:
                    task.status = TaskStatus.PENDING          # retry in the next wave
                    time.sleep(0.2 * task.attempts)            # small back-off
                    self._say(f"  retrying {tid} after error: {exc}")
                    ctx.log("task_retry", task=tid, attempt=task.attempts, error=str(exc))

    def _run_task(self, ctx: RunContext, task: Task, wave: int) -> Exception | None:
        task.status = TaskStatus.RUNNING
        task.attempts += 1
        task.started_at = time.time()
        task.wave = wave
        ctx.log("task_started", task=task.id, agent=task.agent, wave=wave, attempt=task.attempts)
        try:
            result = self.agents[task.agent].run(task, ctx)
        except Exception as exc:  # noqa: BLE001 - every failure is handled by the orchestrator
            task.finished_at = time.time()
            task.status = TaskStatus.FAILED
            ctx.log("task_error", task=task.id, error_type=exc.__class__.__name__, error=str(exc))
            self._say(f"  x {task.id} ({task.agent}): {exc.__class__.__name__}: {exc}")
            return exc
        task.finished_at = time.time()
        task.status = TaskStatus.DONE
        task.error = None
        ctx.log("task_done", task=task.id, result=result, seconds=task.duration_s)
        self._say(f"  ok {task.id} ({task.agent}): {result}")
        return None

    # ------------------------------------------------------------------
    def _finish(self, ctx: RunContext, tasks: list[Task], started: float) -> RunContext:
        statuses = {t.status for t in tasks}
        if statuses == {TaskStatus.DONE}:
            outcome = "completed"
        elif TaskStatus.FAILED in statuses:
            outcome = "failed"
        else:  # blocked at a gate, or the plan was not approved
            outcome = "needs_human"
        ctx.publish("outcome", outcome)
        ctx.publish("elapsed_s", round(time.time() - started, 2))
        ctx.log("run_finished", outcome=outcome)
        write_summary(ctx, tasks)
        (ctx.output_dir / "plan.json").write_text(json.dumps(
            [{"id": t.id, "title": t.title, "agent": t.agent, "depends_on": t.depends_on,
              "needs_approval": t.needs_approval, "status": t.status.value, "attempts": t.attempts,
              "wave": t.wave, "seconds": t.duration_s, "error": t.error} for t in tasks],
            indent=2))
        with (ctx.output_dir / "run_log.jsonl").open("w") as fh:
            for event in ctx.events:
                fh.write(json.dumps(event, default=str) + "\n")
        self._say(f"Run {outcome.upper()} in {ctx.read('elapsed_s')} s -> {ctx.output_dir / 'ENGINEERING_SUMMARY.md'}")
        return ctx

    @staticmethod
    def _prepare_output(output_dir: Path) -> Path:
        output_dir = output_dir.resolve()
        if output_dir.exists() and any(output_dir.iterdir()):
            if not (output_dir / RUN_MARKER).exists():
                raise GuardrailViolation(f"{output_dir} is not empty and was not created by this tool")
            shutil.rmtree(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / RUN_MARKER).write_text("created by agentic_sdlc\n")
        return output_dir

    @staticmethod
    def _plan_text(ctx: RunContext, tasks: list[Task]) -> str:
        lines = [ctx.requirement.problem_statement, "", "Assumptions:"]
        lines += [f"  - {a}" for a in ctx.requirement.assumptions]
        lines += ["", "Tasks:"] + [f"  - {t.id} <- {', '.join(t.depends_on) or 'start'}" for t in tasks]
        return "\n".join(lines)

    @staticmethod
    def _release_text(ctx: RunContext) -> str:
        checks = ctx.read("validation", {}).get("checks", [])
        lines = ["Validation:"] + [f"  - {n}: {'PASS' if ok else 'FAIL'} ({d})" for n, ok, d in checks]
        lines += ["Review docs/RISKS_AND_VALIDATION.md and the generated code before approving."]
        return "\n".join(lines)

    def _say(self, message: str) -> None:
        if self.verbose:
            print(message, flush=True)
