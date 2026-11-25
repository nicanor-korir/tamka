"""Sign in with a phone number and a code sent by text (M8-05; docs/05-API.md → Phone sign-in).

Off until the owner picks a provider: with SMS_PROVIDER empty, `GET /v1/auth/methods` lists email
only, the web hides "Continue with phone number", and the phone routes answer `404
phone_sign_in_off`.

- GET /v1/auth/methods: public. `{methods: ["email"] | ["email", "phone"], phone_countries?}`.
- POST /v1/auth/phone/code {phone}: session + CSRF. Texts a 6-digit code to the number (E.164,
  Kenya by default). Always the same answer whether or not the number has an account (no
  account is looked up). The code is bound to this session, works once, for 10 minutes, with 5
  tries; a new one replaces this session's earlier ones. Limits: one per number a minute, 5 an
  hour and 10 a day per number, PHONE_CODES_PER_HOUR_PER_IP per IP.
- POST /v1/auth/phone/verify {phone, code}: session + CSRF, the session that asked for the code.
  A guest is signed in: the account with that number (or a new one) gets this guest's progress,
  as a magic link does, and only this browser gets the user session (S-01). An account
  scheduled for deletion gets the restore cookie instead (M8-03). A signed-in account adds the
  number to itself (`409 phone_in_use` when another account has it).
- DELETE /v1/me/phone: session + CSRF, accounts only. Removes the number; `409
  last_sign_in_method` when the account has no email to sign in with.

Neither numbers nor codes are stored in `phone_codes`: only HMACs with `Settings.phone_key`. The
number is stored on the account (`users.phone`) like the email. Nothing here logs a number or a
code (the console provider logs the text in dev only), and no analytics event is emitted.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from tamka.auth.magic import ScheduledDeletionOut, VerifyOut, merge_guest, user_out
from tamka.auth.phone_number import PhoneError, country_allowed, normalise_phone
from tamka.auth.session import (
    AppSettings,
    Csrf,
    CurrentLearner,
    DbSession,
    Learner,
    RestoreGrant,
    set_restore_cookie,
    set_session_cookies,
)
from tamka.auth.sms import Sms, SmsError, SmsProvider, code_text, get_sms_provider
from tamka.core.errors import ApiError
from tamka.core.ratelimit import RateLimiter, client_ip
from tamka.core.settings import Settings
from tamka.models import Guest, PhoneCode, User

log = logging.getLogger("tamka.auth")
router = APIRouter(prefix="/v1", tags=["auth"])

CODE_DIGITS = 6
CODE_TTL = timedelta(minutes=10)
MAX_TRIES = 5  # wrong codes before a code stops working
RESEND_AFTER = timedelta(seconds=60)
PER_NUMBER_HOUR = 5
PER_NUMBER_DAY = 10
# Wrong codes per number a day, across codes and sessions: guessing a code stays at about one in
# 100 000 a day for a number someone is targeting.
WRONG_PER_NUMBER_DAY = 10
KEEP = timedelta(days=2)
VERIFY_TRIES_PER_CODE_LIMIT = 6  # per-IP verify limit = this x PHONE_CODES_PER_HOUR_PER_IP

code_ip_limiter = RateLimiter(limit=10, window_s=3600)
verify_ip_limiter = RateLimiter(limit=60, window_s=3600)


def utcnow() -> datetime:
    """The clock (tests move it)."""
    return datetime.now(UTC)


# ───────────── hashing ─────────────


def phone_hash(key: bytes, e164: str) -> str:
    return hmac.new(key, f"phone:{e164}".encode(), hashlib.sha256).hexdigest()


def code_hash(key: bytes, code_id: uuid.UUID, code: str) -> str:
    """Bound to the row, so equal codes never hash alike."""
    return hmac.new(key, f"code:{code_id}:{code}".encode(), hashlib.sha256).hexdigest()


def new_code() -> str:
    return f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"


def _lock_number(db: Session, hashed: str) -> None:
    """Serialise everything about one number (the limits, the tries, creating its account) until
    the transaction ends."""
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": int(hashed[:15], 16)})


def _owned_by(learner: Learner) -> ColumnElement[bool]:
    """Codes asked for by this session."""
    column = PhoneCode.user_id if learner.kind == "user" else PhoneCode.guest_id
    return column == learner.id


# ───────────── schemas ─────────────


class MethodsOut(BaseModel):
    methods: list[Literal["email", "phone"]]
    # With phone on: the country calling codes a code can be texted to (PHONE_COUNTRIES).
    phone_countries: list[str] | None = None


class PhoneCodeIn(BaseModel):
    phone: str = Field(min_length=1, max_length=40)


class PhoneCodeOut(BaseModel):
    phone: str  # the number in E.164, as it was understood
    expires_in_s: int
    resend_after_s: int


class PhoneVerifyIn(BaseModel):
    phone: str = Field(min_length=1, max_length=40)
    code: str = Field(min_length=1, max_length=20)


# ───────────── helpers ─────────────


def _provider(settings: Settings) -> SmsProvider:
    provider = get_sms_provider(settings) if settings.phone_enabled else None
    if provider is None:
        raise ApiError(404, "phone_sign_in_off", "Signing in with a phone number isn't on yet.")
    return provider


def _number(raw: str, settings: Settings) -> str:
    try:
        e164 = normalise_phone(raw)
    except PhoneError as exc:
        raise ApiError(400, "invalid_phone", str(exc)) from exc
    if not country_allowed(e164, settings.phone_country_codes):
        codes = settings.phone_country_codes
        where = "Kenyan numbers (+254)" if codes == ["254"] else "+" + ", +".join(codes)
        raise ApiError(400, "phone_not_supported", f"Tamka can only text {where} for now.")
    return e164


def _too_many(message: str, retry_after_s: int | None = None) -> ApiError:
    extra = {"retry_after_s": retry_after_s} if retry_after_s is not None else None
    return ApiError(429, "rate_limited", message, extra)


def _invalid_code() -> ApiError:
    return ApiError(
        400, "invalid_code", "That code isn't right, or it has expired. Check it or get a new one."
    )


# ───────────── routes ─────────────


@router.get("/auth/methods", response_model=MethodsOut, response_model_exclude_none=True)
def sign_in_methods(settings: AppSettings) -> MethodsOut:
    """How people can sign in: email always; phone once a provider is configured (M8-05)."""
    if settings.phone_enabled:
        return MethodsOut(methods=["email", "phone"], phone_countries=settings.phone_country_codes)
    return MethodsOut(methods=["email"])


@router.post("/auth/phone/code", response_model=PhoneCodeOut)
def request_code(
    body: PhoneCodeIn,
    request: Request,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
) -> PhoneCodeOut:
    provider = _provider(settings)
    e164 = _number(body.phone, settings)
    ip = client_ip(request, settings.trusted_proxy_hops)
    if not code_ip_limiter.allow(f"ip:{ip}", limit=settings.phone_codes_per_hour_per_ip):
        raise _too_many("Too many codes asked for from here. Try again in an hour.")

    key = settings.phone_key
    hashed = phone_hash(key, e164)
    now = utcnow()
    _lock_number(db, hashed)
    db.execute(delete(PhoneCode).where(PhoneCode.created_at < now - KEEP))  # retention
    sent = list(
        db.scalars(
            select(PhoneCode.created_at)
            .where(PhoneCode.phone_hash == hashed, PhoneCode.created_at > now - timedelta(days=1))
            .order_by(PhoneCode.created_at.desc())
        )
    )
    if sent and sent[0] > now - RESEND_AFTER:
        wait = int((sent[0] + RESEND_AFTER - now).total_seconds()) + 1
        db.commit()
        raise _too_many("Wait a minute before asking for another code.", retry_after_s=wait)
    if len(sent) >= PER_NUMBER_DAY or sum(t > now - timedelta(hours=1) for t in sent) >= (
        PER_NUMBER_HOUR
    ):
        db.commit()
        raise _too_many("Too many codes for this number. Try again later, or use your email.")

    # Only the newest code of this session works.
    db.execute(
        update(PhoneCode)
        .where(PhoneCode.phone_hash == hashed, _owned_by(learner), PhoneCode.used_at.is_(None))
        .values(used_at=now)
    )
    code = new_code()
    code_id = uuid.uuid4()
    db.add(
        PhoneCode(
            id=code_id,
            phone_hash=hashed,
            code_hash=code_hash(key, code_id, code),
            guest_id=learner.id if learner.kind == "guest" else None,
            user_id=learner.id if learner.kind == "user" else None,
            created_at=now,
            expires_at=now + CODE_TTL,
        )
    )
    db.commit()
    try:
        provider.send(Sms(to=e164, text=code_text(code, settings.web_base_url), code=code))
    except SmsError as exc:
        # Not sent: the code never existed, so it neither works nor counts against the number.
        db.execute(delete(PhoneCode).where(PhoneCode.id == code_id))
        db.commit()
        log.error("sign-in code text failed", extra={"provider": provider.name, "error": str(exc)})
        raise ApiError(503, "sms_unavailable", "We couldn't send the text. Try again.") from exc
    return PhoneCodeOut(
        phone=e164,
        expires_in_s=int(CODE_TTL.total_seconds()),
        resend_after_s=int(RESEND_AFTER.total_seconds()),
    )


@router.post("/auth/phone/verify", response_model=VerifyOut, response_model_exclude_none=True)
def verify_code(
    body: PhoneVerifyIn,
    request: Request,
    response: Response,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
) -> VerifyOut:
    _provider(settings)
    e164 = _number(body.phone, settings)
    code = "".join(body.code.split())
    ip = client_ip(request, settings.trusted_proxy_hops)
    per_ip = settings.phone_codes_per_hour_per_ip * VERIFY_TRIES_PER_CODE_LIMIT
    if not verify_ip_limiter.allow(f"ip:{ip}", limit=per_ip):
        raise _too_many("Too many tries from here. Try again in an hour.")

    key = settings.phone_key
    hashed = phone_hash(key, e164)
    now = utcnow()
    _lock_number(db, hashed)
    wrong_today = db.scalar(
        select(func.coalesce(func.sum(PhoneCode.attempts), 0)).where(
            PhoneCode.phone_hash == hashed, PhoneCode.created_at > now - timedelta(days=1)
        )
    )
    if (wrong_today or 0) >= WRONG_PER_NUMBER_DAY:
        db.commit()
        raise _too_many("Too many wrong codes for this number. Try again tomorrow, or use email.")
    row = db.scalar(
        select(PhoneCode)
        .where(PhoneCode.phone_hash == hashed, _owned_by(learner), PhoneCode.used_at.is_(None))
        .order_by(PhoneCode.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if row is None or row.expires_at <= now:
        db.commit()
        raise _invalid_code()
    good = len(code) == CODE_DIGITS and code.isascii() and code.isdigit()
    if not (good and hmac.compare_digest(row.code_hash, code_hash(key, row.id, code))):
        row.attempts += 1
        burned = row.attempts >= MAX_TRIES
        if burned:
            row.used_at = now
        db.commit()
        if burned:
            raise _too_many("Too many wrong codes. Get a new one.")
        raise _invalid_code()
    row.used_at = now

    account = db.scalar(select(User).where(User.phone == e164, User.deleted_at.is_(None)))
    if learner.kind == "user":
        return _add_phone(db, learner, account, e164)

    if account is not None and account.deletion_due_at is not None:
        # Scheduled for deletion (M8-03): no session, no merge yet; "Restore it?" decides.
        db.commit()
        set_restore_cookie(response, RestoreGrant(account.id, (learner.id,)), settings)
        return VerifyOut(
            user=user_out(account),
            scheduled_deletion=ScheduledDeletionOut(due_at=account.deletion_due_at),
        )
    if account is None:
        guest = db.get(Guest, learner.id)
        account = User(phone=e164, timezone=guest.timezone if guest else "Africa/Nairobi")
        db.add(account)
        db.flush()
    merge_guest(db, learner.id, account.id)
    db.commit()
    # Only this browser is signed in; the guest's cookie now resolves to nobody (S-01).
    set_session_cookies(response, Learner(kind="user", id=account.id), settings)
    return VerifyOut(user=user_out(account))


def _add_phone(db: Session, learner: Learner, holder: User | None, e164: str) -> VerifyOut:
    """A signed-in account proved the number: it becomes one of its sign-in methods."""
    if holder is not None and holder.id != learner.id:
        db.commit()  # the code is used either way
        raise ApiError(
            409,
            "phone_in_use",
            "This number already signs in to another Tamka account. Remove it there first.",
        )
    me = db.get(User, learner.id, with_for_update=True)
    if me is None:
        db.rollback()
        raise ApiError(401, "auth_required", "This account no longer exists.")
    me.phone = e164
    db.commit()
    return VerifyOut(user=user_out(me))


@router.delete("/me/phone", status_code=204)
def remove_phone(learner: CurrentLearner, _csrf: Annotated[None, Csrf], db: DbSession) -> Response:
    """Remove the account's phone number, keeping at least one way to sign in."""
    if learner.kind != "user":
        raise ApiError(400, "account_required", "Guests have no phone number to remove.")
    me = db.get(User, learner.id, with_for_update=True)
    if me is None:
        raise ApiError(401, "auth_required", "This account no longer exists.")
    if me.phone is not None:
        if not me.email:
            db.rollback()
            raise ApiError(
                409,
                "last_sign_in_method",
                "Your phone number is how you sign in. Add an email before removing it.",
            )
        me.phone = None
        db.commit()
    return Response(status_code=204)
