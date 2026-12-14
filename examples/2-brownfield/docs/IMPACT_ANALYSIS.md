# Impact analysis

Requirement: Enhance the existing URL shortener: add a max_clicks limit per link; once reached, redirects return 410 and analytics report remaining clicks.

## Impacted modules (most affected first)
- `app/main.py` (score 11)
- `app/schemas.py` (score 7)
- `app/services.py` (score 7)
- `app/models.py` (score 2)

## Impacted request flows
- `POST /api/v1/urls` -> `create_url` -> `services.create_short_url` -> `models.URL` (table `urls`)
- `GET /api/v1/urls/{short_code}/analytics` -> `analytics` -> `services.get_analytics` -> `models.Click` (table `clicks`), `models.URL` (table `urls`)
- `GET /{short_code}` -> `redirect` -> `services.resolve_url` -> `models.Click` (table `clicks`), `models.URL` (table `urls`)

## Existing tests that must keep passing (regression suite)
- `tests/test_api.py`
