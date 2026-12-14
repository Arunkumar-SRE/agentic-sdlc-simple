"""
Validator Agent: nothing is released until it passes these gates.

  1. Syntax      every generated .py file compiles
  2. Guardrails  no forbidden patterns (eval, shell=True, hard-coded secrets...)
  3. Tests       the full test suite runs in a separate process with a timeout
  4. Contract    the app serves every endpoint and status code the architect
                 agreed, read from the app's own OpenAPI spec (in brownfield
                 runs this proves the change is backward compatible)

Failures in 1, 3 or 4 are sent back for repair (RepairNeeded). A guardrail
finding is never auto-repaired: it needs a human (NeedsHuman).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from ..guardrails import scan_code
from ..models import RunContext, Task
from .base import Agent, NeedsHuman, RepairNeeded

TEST_TIMEOUT_S = 180
# Generated code runs in a child process with a minimal environment: no secrets
# from the parent shell are passed in, and the app uses an in-memory database.
SANDBOX_ENV = {key: os.environ[key] for key in ("PATH", "HOME", "SYSTEMROOT", "TEMP", "TMP") if key in os.environ}
SANDBOX_ENV["DATABASE_URL"] = "sqlite://"

DUMP_OPENAPI = "import json, sys; sys.path.insert(0, '.'); from app.main import app; print(json.dumps(app.openapi()))"


class ValidatorAgent(Agent):
    name = "validator"

    def run(self, task: Task, ctx: RunContext) -> str:
        project = ctx.output_dir / "project"
        report: dict = {"checks": []}
        failures: list[str] = []

        # 1. syntax
        bad = []
        for path in sorted(project.rglob("*.py")):
            try:
                compile(path.read_text(encoding="utf-8"), str(path), "exec")
            except SyntaxError as exc:
                bad.append(f"{path.relative_to(project)}:{exc.lineno} {exc.msg}")
        report["checks"].append(("Syntax", not bad, f"{len(bad)} errors" if bad else "all files compile"))
        failures += bad

        # 2. guardrails
        findings = scan_code(project)
        report["checks"].append(("Guardrail scan", not findings, "; ".join(findings) or "no forbidden patterns"))

        # 3. tests
        passed, failed, failing_tests, output = self._run_tests(project)
        report["checks"].append(("Test suite", failed == 0 and passed > 0, f"{passed} passed, {failed} failed"))
        report["tests"] = {"passed": passed, "failed": failed, "failing": failing_tests}
        failures += [f"test failed: {t}" for t in failing_tests]
        if passed == 0 and failed == 0:
            failures.append("test run produced no results: " + output[-300:])

        # 4. API contract
        if ctx.read("api_contract"):
            missing = self._check_contract(ctx, project)
            report["checks"].append(("API contract", not missing, "; ".join(missing) or "all endpoints match"))
            failures += missing

        ctx.publish("validation", report)
        self._write_report(ctx, report, output)

        if findings:
            raise NeedsHuman("guardrail scan found: " + "; ".join(findings))
        if failures:
            ctx.publish("validation_feedback", failures)
            raise RepairNeeded(f"{len(failures)} validation failure(s)", ["generate_service_code"], failures)
        ctx.publish("validation_feedback", None)
        return f"all checks passed ({passed} tests)"

    # ---------------------------------------------------------------------
    @staticmethod
    def _run_tests(project: Path) -> tuple[int, int, list[str], str]:
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-B", "-m", "pytest", "-o", "addopts=", "-q", "-rf", "-p", "no:cacheprovider"],
                cwd=project, capture_output=True, text=True, timeout=TEST_TIMEOUT_S, env=SANDBOX_ENV,
            )
            output = proc.stdout + proc.stderr
        except subprocess.TimeoutExpired:
            return 0, 1, ["test run timed out"], ""
        passed = sum(int(n) for n in re.findall(r"(\d+) passed", output))
        failed = sum(int(n) for n in re.findall(r"(\d+) (?:failed|error)", output))
        failing = re.findall(r"^FAILED (\S+)", output, flags=re.MULTILINE)
        return passed, failed, failing, output

    def _check_contract(self, ctx: RunContext, project: Path) -> list[str]:
        proc = subprocess.run([sys.executable, "-I", "-B", "-c", DUMP_OPENAPI], cwd=project,
                              capture_output=True, text=True, timeout=60, env=SANDBOX_ENV)
        if proc.returncode != 0:
            return ["app failed to start: " + proc.stderr.strip()[-300:]]
        spec = json.loads(proc.stdout)
        # Save the implemented API contract (OpenAPI) as an output artifact.
        self.write(ctx, "api/openapi.json", json.dumps(spec, indent=2), "api_contract")
        missing = []
        for ep in ctx.read("api_contract"):
            op = spec.get("paths", {}).get(ep["path"], {}).get(ep["method"])
            if op is None:
                missing.append(f"missing endpoint {ep['method'].upper()} {ep['path']}")
                continue
            for status in [ep["success"], *ep["errors"]]:
                if str(status) not in op.get("responses", {}):
                    missing.append(f"{ep['method'].upper()} {ep['path']} does not declare {status}")
        return missing

    def _write_report(self, ctx: RunContext, report: dict, output: str) -> None:
        lines = ["# Validation report", "", "| Check | Result | Detail |", "|---|---|---|"]
        lines += [f"| {name} | {'PASS' if ok else 'FAIL'} | {detail} |" for name, ok, detail in report["checks"]]
        lines += ["", "## Test output (tail)", "```", output.strip()[-2500:], "```"]
        self.write(ctx, "docs/VALIDATION_REPORT.md", "\n".join(lines) + "\n", "doc")
