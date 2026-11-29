"""Structured JSON logging. One JSON object per line; no PII (no IPs, no query strings).

Every string in a line goes through `tamka.core.scrub.scrub` (M7-03): an email address, a
credential, a signed token or an IP address that slips into a message or a traceback is replaced.

The request middleware also records request metrics (`tamka.observability.metrics`, by route
template) and captures unhandled exceptions (`tamka.observability.errors`).
"""

import json
import logging
import sys
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import UTC, datetime

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response

from tamka.core.errors import unhandled_error_response
from tamka.core.request_id import accept_or_new, request_id_var
from tamka.core.scrub import scrub

_STD_ATTRS = set(logging.LogRecord("", 0, "", 0, "", None, None).__dict__) | {"message"}

access_log = logging.getLogger("tamka.access")


# S-01: an email address that reaches a log line anyway (inside an exception: a database error's
# DETAIL, say) is replaced. Tamka's own log calls never pass one (docs/09). M7-03's `scrub` does
# the replacing (and also credentials, signed tokens and public IPs); this is its placeholder.
REDACTED_EMAIL = "[email]"


def _clean(value: object) -> object:
    return scrub(value) if isinstance(value, str) else value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": scrub(record.getMessage()),
            "request_id": getattr(record, "request_id", request_id_var.get()),
        }
        for key, value in record.__dict__.items():
            if key not in _STD_ATTRS and key not in data:
                data[key] = _clean(value)
        if record.exc_info:
            data["exc"] = scrub(self.formatException(record.exc_info))
        return json.dumps(data, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    # Our access middleware replaces uvicorn's (which logs client IPs).
    logging.getLogger("uvicorn.access").disabled = True


async def request_context_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    # Imported here: tamka.observability imports the models and the database layer.
    from tamka.observability import errors
    from tamka.observability.metrics import REGISTRY

    rid = accept_or_new(request.headers.get("x-request-id"))
    token = request_id_var.set(rid)
    start = time.perf_counter()
    status = 500
    try:
        try:
            response = await call_next(request)
        except Exception as exc:
            # Handled here (not in a FastAPI handler) so the request id is still in context.
            # Capturing is best-effort: the 500 envelope goes out whatever happens.
            report = None
            with suppress(Exception):
                report = errors.api_report(request, exc, rid)
            response = unhandled_error_response(
                exc,
                {"fingerprint": report.fingerprint, "route": report.route} if report else None,
            )
            if report is not None:
                with suppress(Exception):
                    sessions = errors.app_sessions(request)
                    await run_in_threadpool(errors.store_safely, sessions, report)
                    errors.forward(errors.app_settings(request), report, exc)
        status = response.status_code
        response.headers["X-Request-ID"] = rid
        return response
    finally:
        elapsed = time.perf_counter() - start
        route = getattr(request.scope.get("route"), "path", None)
        REGISTRY.observe(request.method, route or "unmatched", status, elapsed)
        access_log.info(
            "request",
            extra={
                "request_id": rid,
                "method": request.method,
                # R-13: a listener's invite token is in the path; log the template instead.
                "path": (
                    route or "/v1/listen/{token}"
                    if request.url.path.startswith("/v1/listen/")
                    else request.url.path
                ),
                "status": status,
                "duration_ms": round(elapsed * 1000, 1),
            },
        )
        request_id_var.reset(token)
