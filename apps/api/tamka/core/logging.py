"""Structured JSON logging. One JSON object per line; no PII (no IPs, no query strings)."""

import json
import logging
import re
import sys
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from starlette.requests import Request
from starlette.responses import Response

from tamka.core.errors import unhandled_error_response
from tamka.core.request_id import accept_or_new, request_id_var

_STD_ATTRS = set(logging.LogRecord("", 0, "", 0, "", None, None).__dict__) | {"message"}

access_log = logging.getLogger("tamka.access")


# S-01: an email address that reaches a log line anyway (inside an exception: a database error's
# DETAIL, say) is replaced. Tamka's own log calls never pass one (docs/09).
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
REDACTED_EMAIL = "[email]"


def redact(text: str) -> str:
    return _EMAIL.sub(REDACTED_EMAIL, text)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": redact(record.getMessage()),
            "request_id": getattr(record, "request_id", request_id_var.get()),
        }
        for key, value in record.__dict__.items():
            if key not in _STD_ATTRS and key not in data:
                data[key] = redact(value) if isinstance(value, str) else value
        if record.exc_info:
            data["exc"] = redact(self.formatException(record.exc_info))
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
    rid = accept_or_new(request.headers.get("x-request-id"))
    token = request_id_var.set(rid)
    start = time.perf_counter()
    status = 500
    try:
        try:
            response = await call_next(request)
        except Exception as exc:
            # Handled here (not in a FastAPI handler) so the request id is still in context.
            response = unhandled_error_response(exc)
        status = response.status_code
        response.headers["X-Request-ID"] = rid
        return response
    finally:
        access_log.info(
            "request",
            extra={
                "request_id": rid,
                "method": request.method,
                "path": request.url.path,
                "status": status,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
            },
        )
        request_id_var.reset(token)
