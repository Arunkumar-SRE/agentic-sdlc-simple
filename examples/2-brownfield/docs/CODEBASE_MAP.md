# Codebase map

Built from the code itself with Python's `ast` parser.

## `app/database.py`
- functions: `get_db`, `_sqlite_pragmas`

## `app/main.py`
- route `GET /` -> `root`
- route `GET /favicon.ico` -> `favicon`
- route `GET /health` -> `health`
- route `GET /ready` -> `ready`
- route `GET /metrics` -> `prometheus_metrics`
- route `POST /api/v1/urls` -> `create_url` -> `services.create_short_url`
- route `GET /api/v1/urls/{short_code}/analytics` -> `analytics` -> `services.get_analytics`
- route `GET /{short_code}` -> `redirect` -> `services.resolve_url`
- functions: `_error`, `rate_limit`, `root`, `favicon`, `health`, `ready`, `prometheus_metrics`, `create_url`, `analytics`, `redirect`

## `app/metrics.py`
- functions: `_fmt`, `inc`, `counter`, `observe`, `request_started`, `request_finished`, `in_flight`, `window`, `uptime_seconds`, `render`, `reset`

## `app/models.py`
- table `urls` (class `URL`)
- table `clicks` (class `Click`)
- classes: `URL`, `Click`
- functions: `utcnow`

## `app/ops.py`
- route `GET /golden-signals` -> `golden_signals_endpoint`
- route `GET /dashboard` -> `dashboard`
- functions: `_percentile`, `_latency`, `_budget`, `_pool`, `golden_signals`, `golden_signals_endpoint`, `dashboard`

## `app/ratelimit.py`
- classes: `FixedWindowLimiter`
- functions: `__init__`, `allow`, `reset`

## `app/schemas.py`
- classes: `URLCreate`, `URLResponse`, `ClickEvent`, `DayCount`, `ReferrerCount`, `AnalyticsResponse`
- functions: `_normalise_expiry`

## `app/services.py`
- classes: `ServiceError`, `AliasTaken`, `AliasReserved`, `LinkNotFound`, `LinkExpired`, `CodeGenerationExhausted`
- functions: `generate_code`, `create_short_url`, `_get_url`, `record_click`, `resolve_url`, `get_analytics`

## `tests/conftest.py`
- functions: `session_factory`, `client`, `override`

## `tests/test_api.py`
- functions: `create`, `test_create_redirect_and_analytics`, `test_unknown_code_404_for_redirect_and_analytics`, `test_invalid_inputs_rejected`, `test_custom_alias_conflict_409`, `test_reserved_alias_rejected`, `test_expiry_in_past_rejected_and_tz_aware_accepted`, `test_expired_link_returns_410`, `test_code_collision_is_retried`, `test_collision_exhaustion_returns_503`, `test_redirect_survives_click_write_failure`, `test_rate_limit_returns_429`, `test_health_ready_metrics_and_request_id`, `flaky_commit`
