"""Observability routes (M7-03; docs/05-API.md → Observability).

- `GET /metrics`: request metrics in the Prometheus text format. **Internal only**: answered
  only for a direct request (no proxy header) from a loopback or private address, i.e. from inside
  the Docker network or the API container, and with `Authorization: Bearer <METRICS_TOKEN>` when
  that is set. Everything else gets a plain 404, so the public site (Caddy → Next → API, which
  adds X-Forwarded-For) can't reach it; Caddy also refuses `/api/metrics` (docs/11).
- `POST /v1/client-errors`: a browser's error report (apps/web: the error boundary and the
  global handler). No session or CSRF header (it is sent with `navigator.sendBeacon`); at most
  4 KB; CLIENT_ERRORS_PER_HOUR per IP (the IP is used in memory for the limit and never stored)
  and 600 an hour per API process in all. Stored scrubbed (`tamka.observability.errors`). 204.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging

from fastapi import APIRouter, Request, Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from tamka import __version__
from tamka.auth.magic import client_ip
from tamka.auth.session import AppSettings
from tamka.core.errors import ApiError
from tamka.core.ratelimit import RateLimiter
from tamka.core.settings import Settings

from .errors import ClientErrorIn, app_sessions, client_report, forward, store_safely
from .metrics import REGISTRY

router = APIRouter(tags=["observability"])
log = logging.getLogger("tamka.errors")

CLIENT_ERROR_MAX_BYTES = 4096
client_error_limiter = RateLimiter(limit=20, window_s=3600)
client_error_total = RateLimiter(limit=600, window_s=3600)
_PROXY_HEADERS = ("x-forwarded-for", "forwarded", "x-real-ip", "x-forwarded-host")


def metrics_allowed(request: Request, settings: Settings) -> bool:
    """Only an unproxied request from inside the network, with the token when one is set."""
    if any(h in request.headers for h in _PROXY_HEADERS):
        return False
    host = request.client.host if request.client else ""
    try:
        peer = ipaddress.ip_address(host)
    except ValueError:
        return False
    if not (peer.is_loopback or peer.is_private):
        return False
    if settings.metrics_token:
        given = request.headers.get("authorization", "")
        return hmac.compare_digest(given.encode(), f"Bearer {settings.metrics_token}".encode())
    return True


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request, settings: AppSettings) -> Response:
    if not metrics_allowed(request, settings):
        raise ApiError(404, "not_found", "Not Found")
    return Response(
        REGISTRY.render(__version__), media_type="text/plain; version=0.0.4; charset=utf-8"
    )


@router.post("/v1/client-errors", status_code=204, tags=["observability"])
async def client_errors(request: Request, settings: AppSettings) -> Response:
    """A browser error report (module doc). Always 204 when accepted; the body is never echoed."""
    ip = client_ip(request, settings.trusted_proxy_hops)
    if not client_error_limiter.allow(f"ip:{ip}", limit=settings.client_errors_per_hour):
        raise ApiError(429, "rate_limited", "Too many error reports.")
    if not client_error_total.allow("all"):
        raise ApiError(429, "rate_limited", "Too many error reports.")
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > CLIENT_ERROR_MAX_BYTES):
        raise ApiError(413, "payload_too_large", "Error reports are at most 4 KB.")
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > CLIENT_ERROR_MAX_BYTES:
            raise ApiError(413, "payload_too_large", "Error reports are at most 4 KB.")
    try:
        body = ClientErrorIn.model_validate(json.loads(raw or b"{}"))
    except (ValueError, ValidationError) as exc:
        raise ApiError(400, "validation_error", "Not an error report.") from exc
    report = client_report(body)
    log.warning(
        "client error",
        extra={
            "fingerprint": report.fingerprint,
            "kind": report.kind,
            "route": report.route,
            "release": report.release,
            "error_message": report.message,
        },
    )
    await run_in_threadpool(store_safely, app_sessions(request), report)
    forward(settings, report, None)
    return Response(status_code=204)
