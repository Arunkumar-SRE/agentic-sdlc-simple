# Requirement analysis

**Request:** Build a scalable URL shortener service with APIs, persistence, and analytics.

**Scenario:** greenfield  
**Domain:** url_shortener

## Normalized problem
Build an HTTP service that turns long URLs into short codes, redirects short codes to the long URL, stores links durably, and reports click analytics per link. Redirects are the hot path and must stay fast and available as traffic grows.

## Functional requirements
- Create a short link for an http(s) URL, with an optional custom alias and optional expiry time
- GET /{code} redirects to the long URL (404 unknown code, 410 expired)
- Record every redirect (time, referrer, user agent)
- Analytics per link: total clicks, last access, clicks per day, top referrers
- Health, readiness and Prometheus metrics endpoints for operations

## Non-functional requirements
- Redirect p99 latency under 100 ms at the service
- Redirect availability 99.9%; a failed analytics write must never break a redirect
- Short codes unique without coordination between replicas
- Input validation (only http/https URLs, safe aliases) and per-client rate limiting
- Stateless API tier so it can scale out behind a load balancer

## Ambiguities
| Topic | Question | Default assumption | Risk |
|---|---|---|---|
| scale | What traffic should we size for? | About 1,000 redirects per second at peak and 10 million links | low |
| analytics | Which analytics are needed? | Total clicks, last access, clicks per day and top referrers; no geo or device data | low |
| datastore | Which database? | SQLite for the prototype; PostgreSQL in production through DATABASE_URL | low |
| redirect type | Permanent (301) or temporary (302) redirects? | 302, so browsers do not cache it and every click is counted | low |
| auth | Who may create links? | No login in the prototype; creation is rate-limited instead | low |

Low-risk gaps are assumed and recorded; high-risk gaps stop the run for a human answer.

## Out of scope
- User accounts and a web UI
- Custom domains
- Malware scanning of target URLs (listed as a risk)
