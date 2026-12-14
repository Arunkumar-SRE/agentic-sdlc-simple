# Risks, trade-offs and validation

## Risks and failure scenarios
| Risk | Severity | Mitigation |
|---|---|---|
| Links to phishing or malware | High | Rate limiting now; add a URL reputation check before production |
| One viral link floods the database | Medium | Redis cache for hot codes; 302 keeps counting correct |
| SQLite allows one writer at a time | Medium | Write-ahead logging in the prototype; PostgreSQL in production |
| A click write fails during a database problem | Low | Redirect still served; loss counted in a metric and an SLO |
| Rate limiter and metrics are per process | Low | Gateway rate limiting; Prometheus adds up all replicas |

## Trade-offs
- Random codes with a UNIQUE constraint: no coordination, a rare retry
- 302 instead of 301: correct analytics, more requests reach the service
- Best-effort click writes: redirects stay available, a click can be lost in an outage

## How it was validated
1. Every generated Python file must compile.
2. A guardrail scan blocks unsafe code (eval, shell commands, hard-coded secrets).
3. The full test suite runs in a separate process with an in-memory database.
4. The served API is checked against the agreed contract.
5. A human approves the release.
6. In production: canary release, watch the golden-signals SLOs, roll back on error-budget burn.

## Result of this run
- Syntax: PASS (all files compile)
- Guardrail scan: PASS (no forbidden patterns)
- Test suite: PASS (19 passed, 0 failed)
- API contract: PASS (all endpoints match)
