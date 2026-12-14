# Requirement analysis

**Request:** Enhance the existing URL shortener: add a max_clicks limit per link; once reached, redirects return 410 and analytics report remaining clicks.

**Scenario:** brownfield  
**Domain:** url_shortener

## Normalized problem
Change the existing URL shortener safely: Enhance the existing URL shortener: add a max_clicks limit per link; once reached, redirects return 410 and analytics report remaining clicks.

## Functional requirements
- A link may be created with max_clicks = N; it redirects N times, then answers 410
- Analytics report max_clicks and remaining_clicks

## Non-functional requirements
- Backward compatible: existing requests and responses keep working
- Safe under concurrent redirects: the limit is never exceeded
- All existing tests still pass (regression)

## Ambiguities
| Topic | Question | Default assumption | Risk |
|---|---|---|---|
| default limit | Do existing and new links get a limit by default? | No: max_clicks is optional and links without it stay unlimited | low |

Low-risk gaps are assumed and recorded; high-risk gaps stop the run for a human answer.
