# Change design

Requirement: Enhance the existing URL shortener: add a max_clicks limit per link; once reached, redirects return 410 and analytics report remaining clicks.

## Planned edits
- `app/models.py`: add `max_clicks` (NULL = unlimited) and `click_count` (default 0) to `urls`
- `app/schemas.py`: `URLCreate.max_clicks` (optional, at least 1); return it in `URLResponse`; add `max_clicks` and `remaining_clicks` to analytics
- `app/services.py`: `create_short_url` stores the limit; `resolve_url` checks and counts a click in ONE update statement, so parallel redirects cannot go over the limit; no row updated -> 410 `LinkExhausted`
- `app/services.py`: `get_analytics` reports `max_clicks` and `remaining_clicks`

## API delta (backward compatible)
- `POST /api/v1/urls`: new optional field `max_clicks`; requests without it behave as before
- `GET /{short_code}`: 410 also when the click limit is reached
- `GET /api/v1/urls/{short_code}/analytics`: new fields `max_clicks`, `remaining_clicks`

## Database migration for existing data
```sql
ALTER TABLE urls ADD COLUMN max_clicks INTEGER NULL;
ALTER TABLE urls ADD COLUMN click_count INTEGER NOT NULL DEFAULT 0;
```
Both columns have safe defaults, so existing links stay unlimited.

## Rollout
1. Run the migration, then deploy. Old code ignores the new columns, so rollback is a redeploy.
2. Watch the 410 rate and redirect p99 on the golden-signals dashboard.
