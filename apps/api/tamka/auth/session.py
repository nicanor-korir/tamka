"""Learner sessions and CSRF (docs/05-API.md → Session and auth).

- `tamka_session`: signed (itsdangerous), httpOnly, SameSite=Lax cookie holding the learner
  ({"k": "guest"|"user", "id": uuid}). Guests need no account; sign-up (M3-06) merges them.
- `tamka_csrf`: random token readable by JS. Mutating requests must echo it in `X-CSRF-Token`
  (double-submit). `POST /v1/session/guest` is exempt: it is how a client gets the cookie.
"""

from __future__ import annotations

import hmac
import secrets
import uuid
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel
from sqlalchemy.orm import Session

from tamka.core.db import get_session
from tamka.core.errors import ApiError
from tamka.core.ratelimit import RateLimiter, client_ip
from tamka.core.settings import Settings, get_settings
from tamka.models import Guest, User

SESSION_COOKIE = "tamka_session"
CSRF_COOKIE = "tamka_csrf"
CSRF_HEADER = "X-CSRF-Token"
SESSION_MAX_AGE_S = 180 * 24 * 3600  # guest retention: 180 days of inactivity (docs/09)
_SALT = "tamka.session.v1"
# M8-03: signing in to an account scheduled for deletion gives this instead of a session. It only
# lets `POST /v1/me/restore` restore that account (or `DELETE /v1/me/restore` forget it).
RESTORE_COOKIE = "tamka_restore"
RESTORE_MAX_AGE_S = 3600
_RESTORE_SALT = "tamka.restore.v1"

# New guest sessions per IP (GUEST_SESSIONS_PER_HOUR overrides the cap).
guest_limiter = RateLimiter(limit=120, window_s=3600)


@dataclass(frozen=True)
class Learner:
    kind: Literal["guest", "user"]
    id: uuid.UUID

    @property
    def column(self) -> str:
        """The progress-table column that holds this learner's id."""
        return "user_id" if self.kind == "user" else "guest_id"


def _serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.session_secret, salt=_SALT)


def encode_session(learner: Learner, settings: Settings) -> str:
    return _serializer(settings).dumps({"k": learner.kind, "id": str(learner.id)})


def decode_session(token: str, settings: Settings) -> Learner | None:
    try:
        data = _serializer(settings).loads(token, max_age=SESSION_MAX_AGE_S)
        kind = data["k"]
        if kind not in ("guest", "user"):
            return None
        return Learner(kind=kind, id=uuid.UUID(data["id"]))
    except (BadSignature, KeyError, TypeError, ValueError):
        return None


def _secure(settings: Settings) -> bool:
    return settings.env in ("staging", "production")


def set_session_cookies(response: Response, learner: Learner, settings: Settings) -> None:
    common = {"max_age": SESSION_MAX_AGE_S, "samesite": "lax", "secure": _secure(settings)}
    response.set_cookie(SESSION_COOKIE, encode_session(learner, settings), httponly=True, **common)  # type: ignore[arg-type]
    response.set_cookie(CSRF_COOKIE, secrets.token_urlsafe(24), httponly=False, **common)  # type: ignore[arg-type]


@dataclass(frozen=True)
class RestoreGrant:
    """Who signed in with a magic link to an account scheduled for deletion (M8-03), and the guest
    sessions to merge into it if they restore it (as a sign-in would)."""

    user_id: uuid.UUID
    guests: tuple[uuid.UUID, ...] = ()


def set_restore_cookie(response: Response, grant: RestoreGrant, settings: Settings) -> None:
    """The restore cookie (an hour) and a CSRF cookie for the restore request. The browser's own
    session cookie (a guest's, say) is left as it is."""
    token = URLSafeTimedSerializer(settings.session_secret, salt=_RESTORE_SALT).dumps(
        {"id": str(grant.user_id), "g": [str(g) for g in grant.guests]}
    )
    common = {"samesite": "lax", "secure": _secure(settings)}
    response.set_cookie(
        RESTORE_COOKIE,
        token,
        max_age=RESTORE_MAX_AGE_S,
        httponly=True,
        **common,  # type: ignore[arg-type]
    )
    response.set_cookie(
        CSRF_COOKIE,
        secrets.token_urlsafe(24),
        max_age=SESSION_MAX_AGE_S,
        httponly=False,
        **common,  # type: ignore[arg-type]
    )


def read_restore_cookie(request: Request, settings: Settings) -> RestoreGrant | None:
    token = request.cookies.get(RESTORE_COOKIE)
    if not token:
        return None
    try:
        data = URLSafeTimedSerializer(settings.session_secret, salt=_RESTORE_SALT).loads(
            token, max_age=RESTORE_MAX_AGE_S
        )
        return RestoreGrant(uuid.UUID(data["id"]), tuple(uuid.UUID(g) for g in data["g"]))
    except (BadSignature, KeyError, TypeError, ValueError):
        return None


def _live_user(db: Session, user_id: uuid.UUID) -> bool:
    """The account exists and is active: not scheduled for deletion, not deleted (M8-03). This is
    how "Delete account" signs the person out on every device at once."""
    user = db.get(User, user_id)
    return user is not None and user.deletion_requested_at is None and user.deleted_at is None


def resolve_learner(request: Request, db: Session, settings: Settings) -> Learner | None:
    """The learner behind the session cookie. The cookies of an account scheduled for deletion or
    deleted resolve to nobody (M8-03).

    A guest merged into an account (sign-in) resolves to nobody too (S-01): its progress belongs
    to the account now, but its cookie is not a sign-in. Otherwise whoever asked for a magic link
    (the guest stored on the link) would be signed in as the account once its owner opened the
    link anywhere, so an attacker could request a link for someone else's address and wait for
    them to click it. Only the browser that opens the link gets the user session."""
    token = request.cookies.get(SESSION_COOKIE)
    learner = decode_session(token, settings) if token else None
    if learner is None:
        return None
    if learner.kind == "user":
        return learner if _live_user(db, learner.id) else None
    guest = db.get(Guest, learner.id)
    if guest is None or guest.merged_into is not None:
        return None
    return learner


DbSession = Annotated[Session, Depends(get_session)]
AppSettings = Annotated[Settings, Depends(get_settings)]


def optional_learner(request: Request, db: DbSession, settings: AppSettings) -> Learner | None:
    return resolve_learner(request, db, settings)


def require_learner(request: Request, db: DbSession, settings: AppSettings) -> Learner:
    learner = resolve_learner(request, db, settings)
    if learner is None:
        raise ApiError(401, "auth_required", "Start a session first (POST /v1/session/guest).")
    return learner


def require_csrf(request: Request) -> None:
    cookie = request.cookies.get(CSRF_COOKIE)
    header = request.headers.get(CSRF_HEADER)
    if not cookie or not header or not hmac.compare_digest(cookie, header):
        raise ApiError(403, "csrf_failed", f"Missing or wrong {CSRF_HEADER} header.")


CurrentLearner = Annotated[Learner, Depends(require_learner)]
Csrf = Depends(require_csrf)

router = APIRouter(prefix="/v1", tags=["session"])


class GuestSession(BaseModel):
    guest_id: uuid.UUID


@router.post("/session/guest", response_model=GuestSession)
def start_guest_session(
    request: Request, response: Response, db: DbSession, settings: AppSettings
) -> GuestSession:
    """Create a guest (or keep the current one) and set the session and CSRF cookies. New
    guests are rate-limited per IP (S-01: each is a database row)."""
    current = resolve_learner(request, db, settings)
    if current is not None and current.kind == "user":
        raise ApiError(409, "already_signed_in", "You're signed in; no guest session needed.")
    if current is not None:
        learner = current
    else:
        ip = client_ip(request, settings.trusted_proxy_hops)
        if not guest_limiter.allow(f"ip:{ip}", limit=settings.guest_sessions_per_hour):
            raise ApiError(429, "rate_limited", "Too many new sessions from here. Try again later.")
        guest = Guest()
        db.add(guest)
        db.commit()
        learner = Learner(kind="guest", id=guest.id)
    set_session_cookies(response, learner, settings)
    return GuestSession(guest_id=learner.id)
