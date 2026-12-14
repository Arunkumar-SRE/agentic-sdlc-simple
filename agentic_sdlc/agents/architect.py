"""
Architect Agent: designs the system before any code is written.

Greenfield: architecture, data model, scaling path and the API contract.
Brownfield: a backward-compatible change design and the API delta.

The API contract is the single source of truth. The code generator, the test
generator and the validator all work from it, which is how steps that run in
parallel stay consistent with each other.
"""

from __future__ import annotations

import json

from ..models import RunContext, Task
from .base import Agent

# The agreed API: method, path, success status, error statuses.
URL_SHORTENER_CONTRACT = [
    ("post", "/api/v1/urls", 201, [409, 422, 429, 503]),
    ("get", "/{short_code}", 302, [404, 410]),
    ("get", "/api/v1/urls/{short_code}/analytics", 200, [404]),
    ("get", "/health", 200, []),
    ("get", "/ready", 200, [503]),
    ("get", "/metrics", 200, []),
    ("get", "/ops/golden-signals", 200, []),
]

DESIGN_DOC = """# URL shortener: design

## Problem
{problem}

## Assumptions (from requirement analysis)
{assumptions}

## Components
| Component | Job | Prototype | Production |
|---|---|---|---|
| API service | create links, redirect, analytics | FastAPI, stateless | same, several replicas behind a load balancer |
| Link store | short code -> long URL, expiry | SQLite (write-ahead logging on) | PostgreSQL with read replicas |
| Code generator | unique short codes | random 7-character base62 + UNIQUE constraint + retry | same (no coordination between replicas) |
| Click recording | analytics without slowing redirects | insert after the lookup, best-effort | events on a queue, batch inserts |
| Monitoring | golden signals and SLOs | in-process metrics, `/metrics`, `/ops/dashboard` | Prometheus + Grafana, burn-rate alerts |
| Rate limiter | protect capacity | in-memory, per client | API gateway or Redis |

## Request flows
1. **Create:** validate URL and alias -> insert row with a random code -> on a UNIQUE clash pick a new code (up to 5 tries) -> return the short URL.
2. **Redirect (hot path):** look up the code -> 404 unknown, 410 expired -> record the click (a failure here never breaks the redirect) -> 302.
3. **Analytics:** count clicks for one code, by day and by referrer.

## Data model
- `urls(id, short_code UNIQUE, long_url, created_at, expires_at NULL)`
- `clicks(id, url_id, clicked_at, referrer, user_agent)`, index on `(url_id, clicked_at)`

## Scaling path
- The API keeps no state, so it scales out by adding replicas; `/ready` tells the load balancer when one can take traffic.
- Reads dominate: add a Redis cache for popular codes in front of the database.
- Random codes need no central counter: 62^7 = 3.5 trillion codes, collisions are caught by the UNIQUE constraint.
- Click writes move to a queue so a slow analytics store can never slow a redirect.

## Key decisions
| Decision | Why | Trade-off |
|---|---|---|
| Random code + UNIQUE constraint | race-safe, no coordination | a rare retry on collision |
| 302 with `Cache-Control: no-store` | every click reaches us and is counted | more traffic than a cached 301 |
| Best-effort click writes | availability of redirects matters more than one lost click | analytics can miss a click during a database problem (counted in a metric) |
| SQLite in the prototype | runs anywhere with no setup | one writer at a time; PostgreSQL in production via `DATABASE_URL` |
"""


class ArchitectAgent(Agent):
    name = "architect"

    def run(self, task: Task, ctx: RunContext) -> str:
        if task.id == "design_architecture":
            return self._design(ctx)
        if task.id == "define_api_contract":
            return self._contract(ctx)
        if task.id == "design_change":
            return self._change(ctx)
        raise ValueError(f"architect cannot run {task.id}")

    def _design(self, ctx: RunContext) -> str:
        req = ctx.requirement
        doc = DESIGN_DOC.format(problem=req.problem_statement,
                                assumptions="\n".join(f"- {a}" for a in req.assumptions) or "- none")
        self.write(ctx, "docs/DESIGN.md", doc, "doc")
        return "architecture, data model and scaling path written to docs/DESIGN.md"

    def _contract(self, ctx: RunContext) -> str:
        contract = [{"method": m, "path": p, "success": s, "errors": e} for m, p, s, e in URL_SHORTENER_CONTRACT]
        ctx.publish("api_contract", contract)
        self.write(ctx, "api/contract.json", json.dumps(contract, indent=2), "api_contract")
        return f"{len(contract)} endpoints agreed in api/contract.json"

    def _change(self, ctx: RunContext) -> str:
        impact = ctx.read("impact", {})
        edits = [
            ("app/models.py", "add `max_clicks` (NULL = unlimited) and `click_count` (default 0) to `urls`"),
            ("app/schemas.py", "`URLCreate.max_clicks` (optional, at least 1); return it in `URLResponse`; "
                               "add `max_clicks` and `remaining_clicks` to analytics"),
            ("app/services.py", "`create_short_url` stores the limit; `resolve_url` checks and counts a click in "
                                "ONE update statement, so parallel redirects cannot go over the limit; "
                                "no row updated -> 410 `LinkExhausted`"),
            ("app/services.py", "`get_analytics` reports `max_clicks` and `remaining_clicks`"),
        ]
        lines = ["# Change design", "", f"Requirement: {ctx.requirement.raw_text}", "",
                 "## Planned edits", *[f"- `{path}`: {what}" for path, what in edits], "",
                 "## API delta (backward compatible)",
                 "- `POST /api/v1/urls`: new optional field `max_clicks`; requests without it behave as before",
                 "- `GET /{short_code}`: 410 also when the click limit is reached",
                 "- `GET /api/v1/urls/{short_code}/analytics`: new fields `max_clicks`, `remaining_clicks`", "",
                 "## Database migration for existing data",
                 "```sql",
                 "ALTER TABLE urls ADD COLUMN max_clicks INTEGER NULL;",
                 "ALTER TABLE urls ADD COLUMN click_count INTEGER NOT NULL DEFAULT 0;",
                 "```",
                 "Both columns have safe defaults, so existing links stay unlimited.", "",
                 "## Rollout",
                 "1. Run the migration, then deploy. Old code ignores the new columns, so rollback is a redeploy.",
                 "2. Watch the 410 rate and redirect p99 on the golden-signals dashboard."]
        # Backward compatibility: every endpoint of the existing contract must still be served.
        ctx.publish("api_contract", [{"method": m, "path": p, "success": s, "errors": e}
                                     for m, p, s, e in URL_SHORTENER_CONTRACT])
        self.write(ctx, "docs/CHANGE_DESIGN.md", "\n".join(lines) + "\n", "doc")
        return f"{len(edits)} edits planned in docs/CHANGE_DESIGN.md (impacted: {', '.join(impact.get('files', [])) or 'none'})"
