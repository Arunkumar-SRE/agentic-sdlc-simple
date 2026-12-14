"""Base class and shared exceptions for all agents."""

from __future__ import annotations

from ..guardrails import safe_write
from ..llm import LLM
from ..models import RunContext, Task


class RepairNeeded(Exception):
    """
    Raised by the validator when generated output fails a check that an
    earlier step can fix. The orchestrator re-runs `repair_tasks` (with the
    feedback published on the blackboard) and then validates again.
    """

    def __init__(self, message: str, repair_tasks: list[str], feedback: list[str]) -> None:
        super().__init__(message)
        self.repair_tasks = repair_tasks
        self.feedback = feedback


class NeedsHuman(Exception):
    """The agent cannot safely continue without a human decision."""


class Agent:
    """
    An agent is a specialist with one job. It reads what it needs from the
    blackboard (RunContext), does its work, writes files through the
    guardrailed writer, and publishes results for later steps.
    """

    name = "agent"

    def __init__(self, llm: LLM) -> None:
        self.llm = llm

    def run(self, task: Task, ctx: RunContext) -> str:
        """Do the task. Return a one-line result for the run log."""
        raise NotImplementedError

    def write(self, ctx: RunContext, rel_path: str, content: str, kind: str) -> None:
        safe_write(ctx.output_dir, rel_path, content, ctx.read("_written"))
        ctx.add_artifact(rel_path, kind, self.name)
