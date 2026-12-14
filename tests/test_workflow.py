"""
Tests for the agentic workflow itself (not the URL shortener).

Each test runs the real orchestrator in offline mode, so no API key is needed.
"""

import json
import shutil
from pathlib import Path

import pytest

from agentic_sdlc.agents import PlannerAgent, RequirementAgent
from agentic_sdlc.guardrails import GuardrailViolation, safe_write, scan_code
from agentic_sdlc.llm import OfflineLLM
from agentic_sdlc.models import Scenario
from agentic_sdlc.orchestrator import Approver, Orchestrator

ROOT = Path(__file__).resolve().parent.parent
SERVICE = ROOT / "url_shortener"
MANDATORY = "Build a scalable URL shortener service with APIs, persistence, and analytics."
MAX_CLICKS = ("Enhance the existing URL shortener: add a max_clicks limit per link; once reached, "
              "redirects return 410 and analytics report remaining clicks.")


def run(text, out, repo=SERVICE, mode="auto", **kw):
    orchestrator = Orchestrator(approver=Approver(mode), verbose=False)
    return orchestrator.run(text, out, repo_dir=repo, **kw)


def plan(out):
    return {t["id"]: t for t in json.loads((out / "plan.json").read_text())}


# --- understanding the requirement ------------------------------------------------

@pytest.mark.parametrize("text, scenario", [
    (MANDATORY, Scenario.GREENFIELD),
    (MAX_CLICKS, Scenario.BROWNFIELD),
    ("Make links better and track stuff.", Scenario.AMBIGUOUS),
])
def test_requirement_scenario_is_detected(text, scenario):
    assert RequirementAgent(OfflineLLM()).analyze(text).scenario == scenario


def test_out_of_domain_request_has_a_blocking_question():
    req = RequirementAgent(OfflineLLM()).analyze("Build a todo list REST API with users and due dates.")
    assert req.blocking_ambiguities


def test_plan_tasks_only_depend_on_earlier_tasks():
    req = RequirementAgent(OfflineLLM()).analyze(MANDATORY)
    seen = set()
    for task in PlannerAgent(OfflineLLM()).plan(req):
        assert set(task.depends_on) <= seen, f"{task.id} depends on a later task"
        seen.add(task.id)


# --- whole runs ----------------------------------------------------------------------

def test_greenfield_builds_a_service_whose_tests_pass(tmp_path):
    ctx = run(MANDATORY, tmp_path / "run")
    assert ctx.read("outcome") == "completed"
    out = tmp_path / "run"
    assert (out / "project" / "app" / "main.py").exists()
    assert "passed" in (out / "docs" / "VALIDATION_REPORT.md").read_text()


def test_recovery_a_planted_bug_is_caught_and_repaired(tmp_path):
    ctx = run(MANDATORY, tmp_path / "run", inject_fault=True)
    assert ctx.read("outcome") == "completed"
    events = [e["event"] for e in ctx.events]
    assert "repair_started" in events


def test_brownfield_changes_a_copy_and_leaves_the_original_alone(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(SERVICE, repo, ignore=shutil.ignore_patterns("__pycache__", "*.db"))
    before = {p: p.read_bytes() for p in repo.rglob("*.py")}
    ctx = run(MAX_CLICKS, tmp_path / "run", repo=repo)
    assert ctx.read("outcome") == "completed"
    assert {p: p.read_bytes() for p in repo.rglob("*.py")} == before
    assert "max_clicks" in (tmp_path / "run" / "project" / "app" / "services.py").read_text()


def test_brownfield_stops_if_the_code_changed_since_analysis(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(SERVICE, repo, ignore=shutil.ignore_patterns("__pycache__", "*.db"))
    services = repo / "app" / "services.py"
    services.write_text("# someone rewrote this file\n")
    ctx = run(MAX_CLICKS, tmp_path / "run", repo=repo)
    assert ctx.read("outcome") == "needs_human"


@pytest.mark.parametrize("text", ["Make links better and track stuff.",
                                  "Build a todo list REST API with users and due dates."])
def test_unclear_or_unknown_requests_stop_with_questions(text, tmp_path):
    ctx = run(text, tmp_path / "run")
    assert ctx.read("outcome") == "needs_human"
    assert not (tmp_path / "run" / "project").exists()   # nothing was built


def test_an_unknown_change_gets_an_impact_analysis_then_stops(tmp_path):
    ctx = run("Enhance the existing URL shortener: add tags to each link so users can filter by tag.",
              tmp_path / "run")
    assert ctx.read("outcome") == "needs_human"
    assert "app/services.py" in (tmp_path / "run" / "docs" / "IMPACT_ANALYSIS.md").read_text()
    assert not (tmp_path / "run" / "docs" / "PATCH.diff").exists()   # no code was changed


def test_rejecting_the_plan_stops_before_any_work(tmp_path):
    ctx = run(MANDATORY, tmp_path / "run", mode="reject")
    assert ctx.read("outcome") == "needs_human"
    assert all(t["status"] == "skipped" for t in plan(tmp_path / "run").values())


# --- guardrails ------------------------------------------------------------------------

def test_writes_outside_the_run_folder_are_blocked(tmp_path):
    with pytest.raises(GuardrailViolation):
        safe_write(tmp_path, "../escape.txt", "x", set())


def test_risky_code_is_flagged(tmp_path):
    (tmp_path / "bad.py").write_text("eval(input())\n")
    assert scan_code(tmp_path) == ["bad.py: dynamic eval()"]


def test_a_folder_without_the_run_marker_is_never_wiped(tmp_path):
    keep = tmp_path / "important"
    keep.mkdir()
    (keep / "notes.txt").write_text("do not delete")
    with pytest.raises(GuardrailViolation):
        run(MANDATORY, keep)
    assert (keep / "notes.txt").exists()
