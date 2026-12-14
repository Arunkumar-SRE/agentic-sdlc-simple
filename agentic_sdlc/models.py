"""
Core data structures shared by every agent and the orchestrator.

Keeping these in one small file makes the whole system easy to follow:
  Requirement  -> what the human asked for, plus what we understood
  Task         -> one unit of work in the plan (a node in the task graph)
  Artifact     -> a file or document an agent produced
  RunContext   -> the shared "blackboard" every agent reads from and writes to
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class Scenario(str, Enum):
    GREENFIELD = "greenfield"   # build something new
    BROWNFIELD = "brownfield"   # change an existing codebase
    AMBIGUOUS = "ambiguous"     # too unclear to build safely yet


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"          # an upstream task failed or was blocked
    BLOCKED = "blocked"          # waiting on a human decision


@dataclass
class Ambiguity:
    """Something the requirement leaves open."""
    topic: str                   # e.g. "scale", "analytics scope"
    question: str                # what we would ask the requester
    default_assumption: str      # what we will assume if allowed to proceed
    risk: str = "low"            # "low" = safe to assume, "high" = must ask


@dataclass
class Requirement:
    raw_text: str
    scenario: Scenario | None = None
    domain: str | None = None            # e.g. "url_shortener"
    problem_statement: str = ""          # the normalized, engineer-ready version
    functional: list[str] = field(default_factory=list)
    non_functional: list[str] = field(default_factory=list)
    ambiguities: list[Ambiguity] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    out_of_scope: list[str] = field(default_factory=list)

    @property
    def blocking_ambiguities(self) -> list[Ambiguity]:
        return [a for a in self.ambiguities if a.risk == "high"]


@dataclass
class Task:
    """One node in the plan. `depends_on` makes the plan a graph, not a list."""
    id: str
    title: str
    agent: str                          # name of the agent that runs it
    depends_on: list[str] = field(default_factory=list)
    needs_approval: bool = False        # human gate before this task runs
    max_attempts: int = 2               # retry budget for this task
    status: TaskStatus = TaskStatus.PENDING
    attempts: int = 0
    wave: int | None = None             # which parallel wave it ran in
    error: str | None = None
    started_at: float | None = None
    finished_at: float | None = None

    @property
    def duration_s(self) -> float | None:
        if self.started_at and self.finished_at:
            return round(self.finished_at - self.started_at, 3)
        return None


@dataclass
class Artifact:
    path: str                           # relative to the run's output folder
    kind: str                           # "code", "test", "api_contract", "doc"
    produced_by: str


@dataclass
class RunContext:
    """
    The shared blackboard. Agents never call each other directly: they read
    what earlier steps published here and publish their own results. That is
    how steps coordinate (for example the validator posts failures here and
    the code generator reads them on its repair attempt).
    """
    requirement: Requirement
    output_dir: Path
    repo_dir: Path | None = None        # existing codebase, for brownfield
    facts: dict[str, Any] = field(default_factory=dict)
    artifacts: list[Artifact] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def publish(self, key: str, value: Any) -> None:
        with self._lock:
            self.facts[key] = value

    def read(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self.facts.get(key, default)

    def add_artifact(self, path: str, kind: str, produced_by: str) -> None:
        with self._lock:
            # replace an earlier version of the same file (e.g. after a repair)
            self.artifacts = [a for a in self.artifacts if a.path != path]
            self.artifacts.append(Artifact(path, kind, produced_by))

    def log(self, event: str, **data: Any) -> None:
        """Structured audit trail, written to run_log.jsonl at the end."""
        with self._lock:
            self.events.append({"ts": round(time.time(), 3), "event": event, **data})
