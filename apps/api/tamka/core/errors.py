"""The API error envelope (docs/05-API.md → Error format).

Every error response is `{"error": {"code", "message", "request_id"}}`.
"""

import logging
from http import HTTPStatus
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from tamka.core.request_id import request_id_var

log = logging.getLogger("tamka.errors")

# Default codes for framework-raised HTTP errors.
_STATUS_CODES: dict[int, str] = {
    400: "bad_request",
    401: "auth_required",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    429: "rate_limited",
}


class ApiError(Exception):
    """Raise from handlers: `raise ApiError(404, "item_not_found", "Item … does not exist")`."""

    def __init__(
        self, status: int, code: str, message: str, extra: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        # Extra fields in the error object, e.g. `lexeme_id` on 409 duplicate_lexeme.
        self.extra = extra or {}


def error_response(
    status: int, code: str, message: str, extra: dict[str, Any] | None = None
) -> JSONResponse:
    rid = request_id_var.get()
    body = {**(extra or {}), "code": code, "message": message, "request_id": rid}
    return JSONResponse(
        status_code=status,
        content={"error": body},
        headers={"X-Request-ID": rid},
    )


async def _api_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return error_response(exc.status, exc.code, exc.message, exc.extra)


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = _STATUS_CODES.get(exc.status_code, f"http_{exc.status_code}")
    detail = exc.detail if isinstance(exc.detail, str) else HTTPStatus(exc.status_code).phrase
    return error_response(exc.status_code, code, detail)


async def _validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    parts = []
    for err in exc.errors()[:5]:
        loc = ".".join(str(p) for p in err.get("loc", ()) if p != "body")
        parts.append(f"{loc}: {err.get('msg', 'invalid')}" if loc else str(err.get("msg")))
    return error_response(400, "validation_error", "; ".join(parts) or "Invalid request")


async def _storage_error(_: Request, exc: Exception) -> JSONResponse:
    """Object storage down or refusing (S-01): a clear 503 instead of a 500, after the S3
    client's own timeouts and retries (tamka.storage.s3). Lessons keep working meanwhile: their
    audio URLs are signed locally, without calling storage."""
    response = getattr(exc, "response", None)
    code = response.get("Error", {}).get("Code") if isinstance(response, dict) else None
    log.error("storage unavailable", extra={"error": type(exc).__name__, "code": code})
    return error_response(
        503, "storage_unavailable", "Audio storage is unavailable right now. Try again soon."
    )


def unhandled_error_response(exc: Exception, extra: dict[str, Any] | None = None) -> JSONResponse:
    """500 envelope without leaking internals. Called by the request middleware, which passes
    the error's fingerprint and route (M7-03) for the log line."""
    log.error("unhandled error", exc_info=exc, extra=extra or {})
    return error_response(500, "internal_error", "Something went wrong on our side.")


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(BotoCoreError, _storage_error)
    app.add_exception_handler(ClientError, _storage_error)
