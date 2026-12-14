# Risks, trade-offs and validation

## Risks and failure scenarios
| Risk | Severity | Mitigation |
|---|---|---|
| Parallel redirects go over the limit | High | Check and count in one UPDATE ... WHERE click_count < max_clicks |
| Schema change on a large live table | Medium | Nullable column and a default: no table rewrite; run off-peak |
| Clients treat the new 410 as an error | Low | Announce it; watch the 410 rate on the dashboard |
| Edits applied by exact text matching | Medium | Agent stops if the code changed; a human reviews PATCH.diff |

## Trade-offs
- Counter column on `urls` instead of counting `clicks` rows: one fast atomic update
- 410 for both expired and exhausted links: one simple rule for clients

## How it was validated
1. Every generated Python file must compile.
2. A guardrail scan blocks unsafe code (eval, shell commands, hard-coded secrets).
3. The full test suite runs in a separate process with an in-memory database.
4. The existing tests run unchanged (regression), and the contract check proves the old API still works.
5. A human approves the release.
6. In production: canary release, watch the golden-signals SLOs, roll back on error-budget burn.

## Result of this run
- Syntax: PASS (all files compile)
- Guardrail scan: PASS (no forbidden patterns)
- Test suite: PASS (16 passed, 0 failed)
- API contract: PASS (all endpoints match)
