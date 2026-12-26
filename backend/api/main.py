import hmac
import json
import logging
import time
import uuid

import anyio
from django.conf import settings
from django.db import close_old_connections, connection
from fastapi import Depends, FastAPI, Request, Response, status
from fastapi.responses import JSONResponse

from api.rate_limit import get_client_ip, global_ip_rate_limiter
from api.routers import books, notes, power, render, reports, search, users
from apps.core.metrics import metrics

logger = logging.getLogger("cairn.api")

MAX_REQUEST_BODY_BYTES = 1 * 1024 * 1024  # 1 MB per SECURITY_CHECK.md section 9
MAX_IMPORT_BODY_BYTES = 6 * 1024 * 1024  # 6 MB cap solely for base64 ZIP import endpoint


def db_connection_lifecycle():
    """Ensure Django closes stale/old DB connections on the exact worker thread handling the request."""
    close_old_connections()
    try:
        yield
    finally:
        close_old_connections()


api_app = FastAPI(
    title="Cairn API",
    version="1.0.0",
    docs_url="/api/docs" if getattr(settings, "ENABLE_API_DOCS", False) else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if getattr(settings, "ENABLE_API_DOCS", False) else None,
    dependencies=[Depends(db_connection_lifecycle)],
)


@api_app.middleware("http")
async def security_and_logging_middleware(request: Request, call_next):
    """Enforce body size cap, global IP rate limit, security headers, and safe JSON logs."""
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    start = time.monotonic()

    # Enforce 1 MB max body size (6 MB exception strictly for Markdown ZIP import)
    body_limit = (
        MAX_IMPORT_BODY_BYTES
        if request.url.path == "/api/v1/import/markdown"
        else MAX_REQUEST_BODY_BYTES
    )
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > body_limit:
        return JSONResponse(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            content={
                "error": {
                    "code": "payload_too_large",
                    "message": "Request body exceeds size limit.",
                }
            },
        )

    # Enforce global per-IP rate limit (300/min) off the event loop
    client_ip = get_client_ip(request)
    try:
        await anyio.to_thread.run_sync(global_ip_rate_limiter.check, f"ip:{client_ip}")
    except Exception as exc:
        metrics.record_rate_limited()
        status_code = getattr(exc, "status_code", status.HTTP_429_TOO_MANY_REQUESTS)
        detail = getattr(
            exc,
            "detail",
            {"error": {"code": "rate_limited", "message": "Too many requests. Please slow down."}},
        )
        return JSONResponse(status_code=status_code, content=detail)

    response = await call_next(request)

    # Security & caching headers (SECURITY_CHECK.md section 8)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Cache-Control", "private, no-store")
    response.headers["X-Request-ID"] = request_id

    duration_s = time.monotonic() - start
    duration_ms = round(duration_s * 1000, 2)
    if request.url.path != "/metrics":
        metrics.record_request(request.method, request.url.path, response.status_code, duration_s)
    # Never log note content, query secrets, cookies, session IDs, or CSRF tokens
    logger.info(
        json.dumps(
            {
                "event": "api_request",
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": duration_ms,
            }
        )
    )
    return response


# Include routers (power before notes so static /notes/* paths match before /notes/{note_id})
api_app.include_router(users.router, prefix="/api/v1")
api_app.include_router(books.router, prefix="/api/v1")
api_app.include_router(power.router, prefix="/api/v1")
api_app.include_router(notes.router, prefix="/api/v1")
api_app.include_router(render.router, prefix="/api/v1")
api_app.include_router(search.router, prefix="/api/v1")
api_app.include_router(reports.router, prefix="/api/v1")


@api_app.get("/api/v1/health")
def health_check():
    db_ok = True
    try:
        connection.ensure_connection()
    except Exception:
        db_ok = False

    if not db_ok:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "error", "db": "disconnected"},
        )
    return {"status": "ok", "db": "ok"}


@api_app.get("/metrics", include_in_schema=False)
def prometheus_metrics(request: Request):
    """Expose Prometheus exposition metrics (bearer-token protected in production)."""
    expected_token = getattr(settings, "METRICS_TOKEN", "")
    if not expected_token:
        if not getattr(settings, "DEBUG", False):
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content={"error": {"code": "not_found", "message": "Not found"}},
            )
    else:
        auth = request.headers.get("authorization") or ""
        provided = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not provided or not hmac.compare_digest(provided, expected_token):
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"error": {"code": "unauthorized", "message": "Invalid metrics token"}},
            )

    return Response(
        content=metrics.render_prometheus(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )
