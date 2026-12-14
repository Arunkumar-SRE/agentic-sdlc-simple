"""Generated from api/contract.json: the app must serve every agreed endpoint and status code."""
import pytest

from app.main import app

CONTRACT = [
    {
        "method": "post",
        "path": "/api/v1/urls",
        "success": 201,
        "errors": [
            409,
            422,
            429,
            503
        ]
    },
    {
        "method": "get",
        "path": "/{short_code}",
        "success": 302,
        "errors": [
            404,
            410
        ]
    },
    {
        "method": "get",
        "path": "/api/v1/urls/{short_code}/analytics",
        "success": 200,
        "errors": [
            404
        ]
    },
    {
        "method": "get",
        "path": "/health",
        "success": 200,
        "errors": []
    },
    {
        "method": "get",
        "path": "/ready",
        "success": 200,
        "errors": [
            503
        ]
    },
    {
        "method": "get",
        "path": "/metrics",
        "success": 200,
        "errors": []
    },
    {
        "method": "get",
        "path": "/ops/golden-signals",
        "success": 200,
        "errors": []
    }
]


@pytest.mark.parametrize("endpoint", CONTRACT, ids=lambda e: f"{e['method'].upper()} {e['path']}")
def test_endpoint_matches_contract(endpoint):
    operation = app.openapi()["paths"][endpoint["path"]][endpoint["method"]]
    for status in [endpoint["success"], *endpoint["errors"]]:
        assert str(status) in operation["responses"], f"status {status} not declared"
