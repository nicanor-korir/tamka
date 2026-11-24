"""Save progress with an email magic link (M3-06) and the guest → user merge.

- POST /v1/auth/magic-link {email}: session + CSRF. Always 204 (no account enumeration).
  Rate-limited to 5 per hour per IP and per email. The link works once and expires in 15 min;
  only its SHA-256 is stored.
- POST /v1/auth/verify {token}: no CSRF (the one-time token is the credential, and the link is
  often opened in another browser). Creates the user if needed, merges the guest that asked for
  the link and this browser's guest, and sets a user session. For an account scheduled for
  deletion (M8-03) it sets a restore cookie instead and says so (`scheduled_deletion`).
- POST /v1/auth/logout: CSRF. Clears the cookies.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from tamka.account.settings import merged as merged_settings
from tamka.auth.email import EmailError, get_email_sender, magic_link_email
from tamka.auth.session import (
    CSRF_COOKIE,
    RESTORE_COOKIE,
    SESSION_COOKIE,
    AppSettings,
    Csrf,
    CurrentLearner,
    DbSession,
    Learner,
    RestoreGrant,
    resolve_learner,
    set_restore_cookie,
    set_session_cookies,
)
from tamka.core.errors import ApiError
from tamka.core.ratelimit import RateLimiter
from tamka.models import Guest, MagicLink, User
from tamka.text import nfc

log = logging.getLogger("tamka.auth")
router = APIRouter(prefix="/v1/auth", tags=["auth"])

LINK_TTL = timedelta(minutes=15)
magic_link_limiter = RateLimiter(limit=5, window_s=3600)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class MagicLinkIn(BaseModel):
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def _normalise(cls, v: str) -> str:
        v = nfc(v).strip().lower()
        if not _EMAIL.match(v):
            raise ValueError("enter an email address like name@example.com")
        return v


class VerifyIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class UserOut(BaseModel):
    id: uuid.UUID
    email: str


class ScheduledDeletionOut(BaseModel):
    due_at: datetime  # when the deletion becomes final; until then the account can be restored


class VerifyOut(BaseModel):
    user: UserOut
    # M8-03: the account is scheduled for deletion. No session was started: the browser got a
    # restore cookie instead, for `POST /v1/me/restore`.
    scheduled_deletion: ScheduledDeletionOut | None = None


def create_magic_link(
    db: Session, email: str, *, ttl: timedelta, guest_id: uuid.UUID | None = None
) -> str:
    """Store a one-time sign-in link for `email` (only its SHA-256) and return the raw token.
    The caller commits. Sign-in links last LINK_TTL; reviewer invitations (P7) longer."""
    token = secrets.token_urlsafe(32)
    db.add(
        MagicLink(
            token_hash=_hash(token),
            email=email,
            guest_id=guest_id,
            expires_at=datetime.now(UTC) + ttl,
        )
    )
    return token


# ───────────── merge ─────────────


def merge_guest(db: Session, guest_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    """Move a guest's progress to a user, in the caller's transaction. Returns False if the guest
    is unknown or already merged. Rules (docs/04-DATA-MODEL.md): attempts, cards, enrolments,
    lesson completions and reports are re-owned; when both have a card for a lexeme the one with
    the later last_review wins (the loser's review logs move to it); when both are enrolled in a
    language the user's enrolment wins; the guest's settings fill in the account's unset ones."""
    guest = db.get(Guest, guest_id, with_for_update=True)
    if guest is None or guest.merged_into is not None:
        return False
    p = {"g": guest_id, "u": user_id}
    # The attempts trigger allows exactly this re-owning while the flag is set (migration 0004).
    db.execute(text("SET LOCAL tamka.merging = 'on'"))
    db.execute(text("UPDATE attempts SET user_id = :u, guest_id = NULL WHERE guest_id = :g"), p)
    db.execute(text("SET LOCAL tamka.merging = 'off'"))

    # Cards: resolve duplicates by last_review, then re-own the rest.
    dupes = db.execute(
        text(
            "SELECT g.id AS gid, u.id AS uid, "
            "COALESCE(g.last_review, '-infinity') > COALESCE(u.last_review, '-infinity') "
            "AS guest_wins "
            "FROM cards g JOIN cards u ON u.lexeme_id = g.lexeme_id "
            "WHERE g.guest_id = :g AND u.user_id = :u"
        ),
        p,
    ).all()
    for gid, uid, guest_wins in dupes:
        winner, loser = (gid, uid) if guest_wins else (uid, gid)
        db.execute(
            text("UPDATE review_logs SET card_id = :w WHERE card_id = :l"),
            {"w": winner, "l": loser},
        )
        db.execute(text("DELETE FROM cards WHERE id = :l"), {"l": loser})
    db.execute(text("UPDATE cards SET user_id = :u, guest_id = NULL WHERE guest_id = :g"), p)

    db.execute(
        text(
            "DELETE FROM enrolments g USING enrolments u "
            "WHERE g.guest_id = :g AND u.user_id = :u AND u.lang = g.lang"
        ),
        p,
    )
    for table in ("enrolments", "lesson_completions", "review_sessions", "reports"):
        db.execute(text(f"UPDATE {table} SET user_id = :u, guest_id = NULL WHERE guest_id = :g"), p)
    # Settings (M8-03): the guest's choices fill in what the account hasn't set.
    user = db.get(User, user_id)
    if user is not None and guest.settings:
        user.settings = merged_settings(guest.settings, user.settings)
    guest.merged_into = user_id
    return True


# ───────────── routes ─────────────


def client_ip(request: Request, trusted_hops: int) -> str:
    """The learner's IP for rate limits. Each trusted proxy appends the address it saw to
    X-Forwarded-For, so the client is the entry `trusted_hops` from the right; anything further
    left could be spoofed by the client and is ignored."""
    peer = request.client.host if request.client else "unknown"
    if trusted_hops <= 0:
        return peer
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    if len(hops) < trusted_hops:
        return peer
    return hops[-trusted_hops]


@router.post("/magic-link", status_code=204)
def request_magic_link(
    body: MagicLinkIn,
    request: Request,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
) -> Response:
    ip = client_ip(request, settings.trusted_proxy_hops)
    if not magic_link_limiter.allow(
        f"ip:{ip}", f"email:{body.email}", limit=settings.magic_link_per_hour
    ):
        raise ApiError(429, "rate_limited", "Too many sign-in links. Try again in an hour.")
    token = create_magic_link(
        db, body.email, ttl=LINK_TTL, guest_id=learner.id if learner.kind == "guest" else None
    )
    db.commit()
    link = f"{settings.web_base_url.rstrip('/')}/auth/callback?token={token}"
    try:
        get_email_sender(settings).send(magic_link_email(body.email, link))
    except EmailError as exc:
        log.error("magic link email failed", extra={"error": str(exc)})
        raise ApiError(503, "email_unavailable", "We couldn't send the email. Try again.") from exc
    return Response(status_code=204)


@router.post("/verify", response_model=VerifyOut, response_model_exclude_none=True)
def verify(
    body: VerifyIn, request: Request, response: Response, db: DbSession, settings: AppSettings
) -> VerifyOut:
    link = db.scalar(
        select(MagicLink).where(MagicLink.token_hash == _hash(body.token)).with_for_update()
    )
    now = datetime.now(UTC)
    if link is None or link.used_at is not None or link.expires_at <= now:
        raise ApiError(400, "invalid_token", "This link has expired or was already used.")
    link.used_at = now

    current = resolve_learner(request, db, settings)
    guests = [
        g for g in (link.guest_id, current.id if current and current.kind == "guest" else None) if g
    ]
    user = db.scalar(select(User).where(User.email == link.email, User.deleted_at.is_(None)))
    if user is not None and user.deletion_due_at is not None:
        # Scheduled for deletion (M8-03): no session, no merge yet; "Restore it?" decides.
        db.commit()
        set_restore_cookie(response, RestoreGrant(user.id, tuple(dict.fromkeys(guests))), settings)
        return VerifyOut(
            user=UserOut(id=user.id, email=str(user.email)),
            scheduled_deletion=ScheduledDeletionOut(due_at=user.deletion_due_at),
        )
    if user is None:
        first_guest = db.get(Guest, guests[0]) if guests else None
        user = User(
            email=link.email, timezone=first_guest.timezone if first_guest else "Africa/Nairobi"
        )
        db.add(user)
        db.flush()
    for guest_id in dict.fromkeys(guests):  # dedupe, keep order
        merge_guest(db, guest_id, user.id)
    db.commit()

    set_session_cookies(response, Learner(kind="user", id=user.id), settings)
    return VerifyOut(user=UserOut(id=user.id, email=str(user.email)))


@router.post("/logout", status_code=204)
def logout(_csrf: Annotated[None, Csrf], response: Response) -> Response:
    out = Response(status_code=204)
    out.delete_cookie(SESSION_COOKIE)
    out.delete_cookie(CSRF_COOKIE)
    out.delete_cookie(RESTORE_COOKIE)
    return out
