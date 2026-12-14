"""
Planner Agent: breaks the normalized requirement into a task graph.

Each task names the agent that will run it and the tasks it depends on.
Tasks whose dependencies are all done can run at the same time, so the
plan is a DAG (directed acyclic graph), not a checklist. Example for a
greenfield build:

    design_architecture
        +--> define_api_contract --+--> generate_service_code --+
        |                          +--> generate_tests ---------+--> validate --> risk_review --> release_gate
        +--> write_docs -------------------------------------------------------------^
"""

from __future__ import annotations

from ..models import Requirement, Scenario, Task
from .base import Agent


class PlannerAgent(Agent):
    name = "planner"

    def plan(self, req: Requirement) -> list[Task]:
        if req.scenario == Scenario.BROWNFIELD and req.blocking_ambiguities:
            # A change we cannot make safely yet: still map the code and show what it would
            # touch, so the questions we ask are concrete. Then stop for a human.
            return [
                Task("analyze_codebase", "Map modules, APIs and data stores of the existing code", "codebase"),
                Task("impact_analysis", "Find impacted modules, APIs and data flows", "codebase",
                     depends_on=["analyze_codebase"]),
                Task("clarify_requirement", "Ask the requester to resolve blocking ambiguities",
                     "clarifier", depends_on=["impact_analysis"], max_attempts=1),
            ]
        if req.scenario == Scenario.AMBIGUOUS or req.blocking_ambiguities:
            return [Task("clarify_requirement", "Ask the requester to resolve blocking ambiguities",
                         "clarifier", needs_approval=False, max_attempts=1)]

        if req.scenario == Scenario.BROWNFIELD:
            tasks = [
                Task("analyze_codebase", "Map modules, APIs and data stores of the existing code", "codebase"),
                Task("impact_analysis", "Find impacted modules, APIs and data flows", "codebase",
                     depends_on=["analyze_codebase"]),
                Task("design_change", "Design a backward-compatible change and API delta", "architect",
                     depends_on=["impact_analysis"]),
                Task("generate_service_code", "Apply the code change to a copy of the repo", "codegen",
                     depends_on=["design_change"]),
                Task("generate_tests", "Write tests for the new behaviour and the bug fix", "testgen",
                     depends_on=["design_change"]),
                Task("write_docs", "Write change notes", "docwriter", depends_on=["design_change"]),
            ]
        else:
            tasks = [
                Task("design_architecture", "Design components, data model and scaling path", "architect"),
                Task("define_api_contract", "Define the REST API contract", "architect",
                     depends_on=["design_architecture"]),
                Task("generate_service_code", "Generate the service code", "codegen",
                     depends_on=["define_api_contract"]),
                Task("generate_tests", "Generate unit, integration and contract tests", "testgen",
                     depends_on=["define_api_contract"]),
                Task("write_docs", "Write the service README", "docwriter", depends_on=["design_architecture"]),
            ]

        tasks += [
            Task("validate", "Compile, scan, run tests and check the API contract", "validator",
                 depends_on=["generate_service_code", "generate_tests"], max_attempts=1),
            Task("risk_review", "List risks, trade-offs and the validation approach", "reviewer",
                 depends_on=["validate", "write_docs"]),
            Task("release_gate", "Human approval of the generated change", "gate",
                 depends_on=["risk_review"], needs_approval=True, max_attempts=1),
        ]
        return tasks
