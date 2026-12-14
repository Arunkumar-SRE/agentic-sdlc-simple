"""
Test Generation Agent.

It runs at the same time as code generation, and both work from the API
contract, not from each other. So the tests check what was agreed, not just
whatever code was written.

Greenfield (project/tests/):
  conftest.py, test_api.py   integration tests through HTTP, in-memory database
  test_contract.py           generated from api/contract.json: one test per agreed endpoint
Brownfield:
  test_max_clicks.py         tests for the new behaviour; the repository's own tests
                             stay in place and act as the regression suite
"""

from __future__ import annotations

import json

from ..models import RunContext, Task
from .base import Agent
from .codegen import REFERENCE

CONTRACT_TEST = '''"""Generated from api/contract.json: the app must serve every agreed endpoint and status code."""
import pytest

from app.main import app

CONTRACT = {contract}


@pytest.mark.parametrize("endpoint", CONTRACT, ids=lambda e: f"{{e['method'].upper()}} {{e['path']}}")
def test_endpoint_matches_contract(endpoint):
    operation = app.openapi()["paths"][endpoint["path"]][endpoint["method"]]
    for status in [endpoint["success"], *endpoint["errors"]]:
        assert str(status) in operation["responses"], f"status {{status}} not declared"
'''

MAX_CLICKS_TESTS = '''"""Generated for the max_clicks change."""
URL = "https://example.com/limited"


def create(client, **extra):
    return client.post("/api/v1/urls", json={"long_url": URL, **extra})


def test_limit_enforced_then_410(client):
    r = create(client, max_clicks=2)
    assert r.status_code == 201 and r.json()["max_clicks"] == 2
    code = r.json()["short_code"]
    statuses = [client.get(f"/{code}", follow_redirects=False).status_code for _ in range(3)]
    assert statuses == [302, 302, 410]


def test_analytics_reports_remaining_clicks(client):
    code = create(client, max_clicks=3).json()["short_code"]
    client.get(f"/{code}", follow_redirects=False)
    a = client.get(f"/api/v1/urls/{code}/analytics").json()
    assert a["total_clicks"] == 1 and a["max_clicks"] == 3 and a["remaining_clicks"] == 2


def test_unlimited_by_default_is_backward_compatible(client):
    r = create(client)
    assert r.status_code == 201 and r.json()["max_clicks"] is None
    code = r.json()["short_code"]
    assert all(client.get(f"/{code}", follow_redirects=False).status_code == 302 for _ in range(5))
    assert client.get(f"/api/v1/urls/{code}/analytics").json()["remaining_clicks"] is None


def test_max_clicks_must_be_positive(client):
    assert create(client, max_clicks=0).status_code == 422
'''


class TestGenAgent(Agent):
    __test__ = False  # tell pytest this is not a test class
    name = "testgen"

    def run(self, task: Task, ctx: RunContext) -> str:
        if ctx.requirement.scenario.value == "brownfield":
            self.write(ctx, "project/tests/test_max_clicks.py", MAX_CLICKS_TESTS, "test")
            return "4 tests for max_clicks written; the existing tests stay as the regression suite"

        for rel in ["tests/__init__.py", "tests/conftest.py", "tests/test_api.py"]:
            self.write(ctx, f"project/{rel}", (REFERENCE / rel).read_text(encoding="utf-8"), "test")
        contract = ctx.read("api_contract")
        self.write(ctx, "project/tests/test_contract.py",
                   CONTRACT_TEST.format(contract=json.dumps(contract, indent=4)), "test")
        return f"integration tests written, plus {len(contract)} contract tests"
