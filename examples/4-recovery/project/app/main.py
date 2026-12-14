"""HTTP layer of the URL shortener: routes, request logging and error mapping.

Where things live
  main.py       routes (this file)          services.py  business rules (create, redirect, analytics)
  models.py     database tables             schemas.py   request and response shapes
  database.py   database connection         metrics.py   counters and latency for monitoring
  ops.py        golden signals + dashboard  ratelimit.py simple per-client rate limit

Run it:  uvicorn app.main:app   then open http://127.0.0.1:8000/docs
"""
import json
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import metrics, ops, schemas, services
from .database import Base, engine, get_db
from .ratelimit import FixedWindowLimiter

logging.basicConfig(level=logging.INFO, format="%(message)s")
access_log = logging.getLogger("access")
limiter = FixedWindowLimiter(limit=int(os.getenv("RATE_LIMIT_PER_MIN", "120")))


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)  # creates the tables on start-up (production would use migrations)
    yield


app = FastAPI(
    title="URL Shortener",
    version="2.0.0",
    description="Short links with persistence, click analytics, health checks, Prometheus metrics and golden signals.",
    lifespan=lifespan,
)


def _error(description: str) -> dict:
    """Declares an error response in the OpenAPI spec, so the API contract lists every status code."""
    return {"description": description, "content": {"application/json": {"example": {"detail": description}}}}


@app.exception_handler(services.ServiceError)
async def service_error_handler(_: Request, exc: services.ServiceError):
    """services.py raises plain Python errors; this turns them into HTTP status codes (404, 409, 410, ...)."""
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.middleware("http")
async def observability(request: Request, call_next):
    """Runs around every request: measures it for the golden signals and writes one JSON log line."""
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    start, status = time.perf_counter(), 500
    in_flight = metrics.request_started()  # saturation
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        route = getattr(request.scope.get("route"), "path", "unmatched")
        elapsed = time.perf_counter() - start
        metrics.request_finished(request.method, route, status, elapsed, in_flight)  # latency, traffic, errors
        access_log.info(json.dumps({"request_id": request_id, "method": request.method, "route": route,
                                    "status": status, "ms": round(elapsed * 1000, 2)}))


def rate_limit(request: Request) -> None:
    client = request.client.host if request.client else "unknown"
    if not limiter.allow(client):
        metrics.inc("rate_limited_total")
        raise HTTPException(status_code=429, detail="Too many requests")


app.include_router(ops.router)  # /ops/golden-signals and /ops/dashboard


# ---------------------------------------------------------------- operations endpoints
@app.get("/", include_in_schema=False)
def root():
    """Browsers that open the bare address land on the interactive API docs."""
    return RedirectResponse(url="/docs", status_code=307)


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    """Browsers ask for this automatically; answer it so it is not treated as an unknown short code."""
    return Response(status_code=204)


@app.get("/health", tags=["ops"])
def health():
    """Liveness: the process is up."""
    return {"status": "ok"}


@app.get("/ready", tags=["ops"], responses={503: _error("Database unavailable")})
def ready(db: Session = Depends(get_db)):
    """Readiness: the database answers, so the load balancer may send traffic here."""
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return {"status": "ready"}


@app.get("/metrics", response_class=PlainTextResponse, tags=["ops"])
def prometheus_metrics():
    """Prometheus text format: request counts, latency histogram, requests in flight."""
    return metrics.render()


# ---------------------------------------------------------------- product endpoints
@app.post("/api/v1/urls", response_model=schemas.URLResponse, status_code=201, tags=["urls"],
          dependencies=[Depends(rate_limit)],
          responses={409: _error("Short code already exists"), 429: _error("Too many requests"),
                     503: _error("Could not allocate a short code, retry")})
def create_url(payload: schemas.URLCreate, request: Request, db: Session = Depends(get_db)):
    """Create a short link. Optional: custom_alias, expires_at. 422 = invalid input or reserved alias."""
    return services.create_short_url(db, payload, str(request.base_url).rstrip("/"))


@app.get("/api/v1/urls/{short_code}/analytics", response_model=schemas.AnalyticsResponse, tags=["urls"],
         responses={404: _error("Short URL not found")})
def analytics(short_code: str, db: Session = Depends(get_db)):
    """Total clicks, last access, clicks per day, top referrers and recent clicks for one link."""
    return services.get_analytics(db, short_code)


@app.get("/{short_code}", tags=["urls"], status_code=302,
         responses={302: {"description": "Redirect to the long URL"}, 404: _error("Short URL not found"),
                    410: _error("Short URL expired")})
def redirect(short_code: str, request: Request, db: Session = Depends(get_db)):
    """Send the browser to the long URL and record the click.

    302 (temporary) instead of 301 (permanent): browsers do not cache a 302, so every click reaches us and is counted.
    """
    long_url = services.resolve_url(db, short_code, request.headers.get("referer"), request.headers.get("user-agent"))
    return RedirectResponse(url=long_url, status_code=302, headers={"Cache-Control": "no-store"})
