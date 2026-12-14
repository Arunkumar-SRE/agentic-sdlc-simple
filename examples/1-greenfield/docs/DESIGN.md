# URL shortener: design

## Problem
Build an HTTP service that turns long URLs into short codes, redirects short codes to the long URL, stores links durably, and reports click analytics per link. Redirects are the hot path and must stay fast and available as traffic grows.

## Assumptions (from requirement analysis)
- About 1,000 redirects per second at peak and 10 million links
- Total clicks, last access, clicks per day and top referrers; no geo or device data
- SQLite for the prototype; PostgreSQL in production through DATABASE_URL
- 302, so browsers do not cache it and every click is counted
- No login in the prototype; creation is rate-limited instead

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
