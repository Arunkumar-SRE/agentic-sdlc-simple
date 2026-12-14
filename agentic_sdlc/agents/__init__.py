"""Agent registry: the planner refers to agents by these names."""

from .architect import ArchitectAgent
from .codebase import CodebaseAgent
from .codegen import CodeGenAgent
from .planner import PlannerAgent
from .requirement import RequirementAgent
from .review import ClarifierAgent, DocWriterAgent, GateAgent, ReviewerAgent
from .testgen import TestGenAgent
from .validator import ValidatorAgent

AGENT_CLASSES = {
    cls.name: cls
    for cls in (ArchitectAgent, CodebaseAgent, CodeGenAgent, TestGenAgent, DocWriterAgent,
                ValidatorAgent, ReviewerAgent, ClarifierAgent, GateAgent)
}

__all__ = ["AGENT_CLASSES", "PlannerAgent", "RequirementAgent"]
