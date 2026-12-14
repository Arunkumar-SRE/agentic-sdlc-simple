# Change notes

Enhance the existing URL shortener: add a max_clicks limit per link; once reached, redirects return 410 and analytics report remaining clicks.

## What changed
- A link may be created with max_clicks = N; it redirects N times, then answers 410
- Analytics report max_clicks and remaining_clicks

## Upgrade notes
- Run the two `ALTER TABLE` statements in `docs/CHANGE_DESIGN.md` before deploying.
- Old clients keep working: `max_clicks` is optional and links without it stay unlimited.
- New metric `click_limit_reached_total` counts redirects refused because of the limit.
