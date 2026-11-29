"""Request body size caps (S-01; docs/05 → Rate limits and security).

Neither uvicorn nor FastAPI caps a request body, and FastAPI reads a JSON body into memory whole
before validating it, so one large POST could exhaust the API's memory. This middleware answers
`413 payload_too_large` as soon as the declared length (Content-Length) or the bytes actually
received go over the cap:

- `JSON_BODY_MAX` for every route: the largest real body (a reviewer correction) is a few KB;
- `UPLOAD_BODY_MAX` for the raw recording uploads (`…/recording`), which keep their own, smaller
  cap and error (`413 recording_too_large`, tamka.voice.api.raw_audio); this one only bounds what
  is read before that check;
- `STUDIO_IMPORT_MAX` for the admin's studio-clips zip (R-11, `/v1/admin/audio/studio-import`),
  which keeps its own cap and error (`413 zip_too_large`, tamka.admin.studio);
- `LISTENING_UPLOAD_MAX` for a listening-test bundle (R-13, `POST /v1/admin/listening`), which
  keeps its own cap and error (`413 bundle_too_large`, tamka.listening.service).
"""

from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from tamka.core.errors import error_response

JSON_BODY_MAX = 64 * 1024
UPLOAD_BODY_MAX = 1024 * 1024
STUDIO_IMPORT_MAX = 64 * 1024 * 1024 + 1024
STUDIO_IMPORT_PATH = "/v1/admin/audio/studio-import"
LISTENING_UPLOAD_MAX = 96 * 1024 * 1024 + 1024
LISTENING_UPLOAD_PATH = "/v1/admin/listening"
_UPLOAD_SUFFIX = "/recording"
_NO_BODY = frozenset({"GET", "HEAD", "OPTIONS"})
_MESSAGE = "The request body is too large."


class _TooLarge(HTTPException):
    """Raised from `receive` while the app reads the body. An HTTPException, so FastAPI's body
    parsing re-raises it (any other error there becomes a 400) and the API's handler renders it
    as `413 payload_too_large` (tamka.core.errors)."""

    def __init__(self) -> None:
        super().__init__(413, _MESSAGE)


def body_limit_for(path: str) -> int:
    if path == STUDIO_IMPORT_PATH:
        return STUDIO_IMPORT_MAX
    if path == LISTENING_UPLOAD_PATH:
        return LISTENING_UPLOAD_MAX
    return UPLOAD_BODY_MAX if path.endswith(_UPLOAD_SUFFIX) else JSON_BODY_MAX


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in _NO_BODY:
            await self.app(scope, receive, send)
            return
        limit = body_limit_for(scope["path"])
        declared = _content_length(scope)
        if declared is not None and declared > limit:
            await _reject(scope, receive, send)
            return

        received = 0
        started = False

        async def capped_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _TooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, capped_receive, tracking_send)
        except _TooLarge:
            if started:  # can't happen in practice: bodies are read before responding
                raise
            await _reject(scope, receive, send)


def _content_length(scope: Scope) -> int | None:
    for name, value in scope.get("headers", []):
        if name == b"content-length":
            text = value.decode("latin-1").strip()
            # A malformed length is the server's (h11's) problem; treat it as unknown here.
            return int(text) if text.isdigit() else None
    return None


async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
    response = error_response(413, "payload_too_large", _MESSAGE)
    await response(scope, receive, send)
