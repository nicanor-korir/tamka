"""GET/PATCH /v1/me/settings, GET /v1/me/export, POST /v1/me/delete, POST and DELETE
/v1/me/restore (M8-03).

docs/05-API.md → Session and auth → Settings, Your data.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.account import emails
from tamka.account.deletion import (
    AccountError,
    AccountNotFound,
    restore_account,
    schedule_deletion,
)
from tamka.account.export import build_export
from tamka.account.settings import (
    LearnerSettings,
    SettingsPatch,
    owner_row,
    resolve,
)
from tamka.auth.magic import VerifyOut, merge_guest, user_out
from tamka.auth.session import (
    CSRF_COOKIE,
    RESTORE_COOKIE,
    SESSION_COOKIE,
    AppSettings,
    Csrf,
    CurrentLearner,
    DbSession,
    Learner,
    read_restore_cookie,
    resolve_learner,
    set_session_cookies,
)
from tamka.core.errors import ApiError
from tamka.core.ratelimit import RateLimiter
from tamka.models import Enrolment, User
from tamka.storage import ObjectStore, get_object_store

router = APIRouter(prefix="/v1/me", tags=["account"])
Store = Annotated[ObjectStore, Depends(get_object_store)]

export_limiter = RateLimiter(limit=5, window_s=3600)
CONFIRM_WORD = "delete"


class SettingsOut(LearnerSettings):
    """The settings with their defaults, plus the daily goal of the main course (`null` without
    a course) and `main_lang` resolved: the chosen main course if still enrolled, else the most
    recent enrolment (what /learn opens)."""

    daily_min: int | None = None


class SettingsEnvelope(BaseModel):
    settings: SettingsOut


class DeleteIn(BaseModel):
    confirm: str = Field(max_length=40)


class DeletionOut(BaseModel):
    due_at: datetime  # when the deletion becomes final (30 days on); restorable until then
    final_action: Literal[
        "retain", "anonymise"
    ]  # what happens then (ACCOUNT_DELETION_FINAL_ACTION)


class DeleteOut(BaseModel):
    deletion: DeletionOut


def _enrolments(db: Session, learner: Learner) -> list[Enrolment]:
    return list(
        db.scalars(
            select(Enrolment)
            .where(getattr(Enrolment, learner.column) == learner.id)
            .order_by(Enrolment.created_at.desc(), Enrolment.lang)
        )
    )


def settings_out(db: Session, learner: Learner) -> SettingsOut:
    row = owner_row(db, learner)
    current = resolve(row.settings if row is not None else {})
    enrolled = _enrolments(db, learner)
    by_lang = {e.lang: e for e in enrolled}
    main = by_lang.get(current.main_lang or "") or (enrolled[0] if enrolled else None)
    return SettingsOut(
        **current.model_dump(exclude={"main_lang"}),
        main_lang=main.lang if main else None,
        daily_min=main.daily_min if main else None,
    )


@router.get("/settings", response_model=SettingsEnvelope)
def get_settings(learner: CurrentLearner, db: DbSession) -> SettingsEnvelope:
    return SettingsEnvelope(settings=settings_out(db, learner))


@router.patch("/settings", response_model=SettingsEnvelope)
def patch_settings(
    body: SettingsPatch,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
) -> SettingsEnvelope:
    """Change any subset of the settings (guests too: they're kept on the guest and merged into
    the account on sign-in). Only the keys sent change. A course's daily goal and learning reason
    are per course (M8-03b): `PATCH /v1/enrolments/{lang}`."""
    row = owner_row(db, learner)
    if row is None:
        raise ApiError(401, "auth_required", "Start a session first (POST /v1/session/guest).")
    sent = body.model_fields_set
    enrolled = {e.lang for e in _enrolments(db, learner)}
    if "main_lang" in sent and body.main_lang is not None and body.main_lang not in enrolled:
        raise ApiError(400, "language_not_enrolled", f"You aren't learning {body.main_lang}.")
    stored = dict(row.settings)
    for key in sent:
        value = getattr(body, key)
        if value is None and key != "main_lang":
            raise ApiError(400, "validation_error", f"{key} can't be null.")
        if value is None:
            stored.pop(key, None)
        else:
            stored[key] = value
    row.settings = stored
    db.commit()
    return SettingsEnvelope(settings=settings_out(db, learner))


@router.get("/export")
def export_data(
    learner: CurrentLearner, db: DbSession, store: Store, settings: AppSettings
) -> JSONResponse:
    """Everything Tamka holds about you, as a JSON download (docs/09 → User rights)."""
    if not export_limiter.allow(f"learner:{learner.id}", limit=settings.data_export_per_hour):
        raise ApiError(429, "rate_limited", "You've downloaded your data a few times already.")
    data = build_export(db, store, learner)
    day = datetime.now(UTC).date().isoformat()
    return JSONResponse(
        content=data,
        headers={
            "Content-Disposition": f'attachment; filename="tamka-data-{day}.json"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/delete", response_model=DeleteOut)
def delete_me(
    body: DeleteIn,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
) -> JSONResponse:
    """Schedule the account's deletion (tamka.account.deletion): it is deactivated now (signed out
    everywhere) and final in 30 days; until then signing in offers to restore it. The body must
    say `{"confirm": "delete"}`. Emails a confirmation with the date (fails soft). `409
    last_admin` for the only admin account (make someone else an admin first)."""
    if learner.kind != "user":
        raise ApiError(400, "account_required", "Guests have no account to delete.")
    if body.confirm.strip().casefold() != CONFIRM_WORD:
        raise ApiError(400, "confirmation_required", f'Type "{CONFIRM_WORD}" to confirm.')
    try:
        scheduled = schedule_deletion(db, learner.id)
    except AccountNotFound as exc:
        db.rollback()
        raise ApiError(401, "auth_required", "This account no longer exists.") from exc
    except AccountError as exc:  # the last admin (A-01's rule)
        db.rollback()
        raise ApiError(exc.status, exc.code, exc.message) from exc
    db.commit()
    user = db.get(User, learner.id)
    action = settings.account_deletion_final_action
    if user is not None and user.email and not scheduled.already:
        emails.send_soft(
            settings,
            emails.deletion_scheduled(
                user.email,
                due_at=scheduled.due_at,
                final_action=action,
                web=settings.web_base_url,
            ),
        )
    out = DeleteOut(deletion=DeletionOut(due_at=scheduled.due_at, final_action=action))
    res = JSONResponse(content=out.model_dump(mode="json"))
    res.delete_cookie(SESSION_COOKIE)
    res.delete_cookie(CSRF_COOKIE)
    return res


@router.post("/restore", response_model=VerifyOut, response_model_exclude_none=True)
def restore_me(
    request: Request,
    response: Response,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
) -> VerifyOut:
    """Restore an account scheduled for deletion, after signing in to it with a magic link (which
    set the restore cookie instead of a session). Reactivates it exactly as it was, merges the
    guest sessions a sign-in would, and signs this browser in. `401 restore_expired` without a
    valid restore cookie (it lasts an hour: sign in again); `410 account_deleted` once the deletion
    is final."""
    grant = read_restore_cookie(request, settings)
    if grant is None:
        raise ApiError(401, "restore_expired", "Sign in again to restore your account.")
    try:
        restore_account(db, grant.user_id)
    except AccountNotFound as exc:
        db.rollback()
        raise ApiError(410, "account_deleted", "This account has been deleted.") from exc
    current = resolve_learner(request, db, settings)
    guests = [*grant.guests, current.id if current and current.kind == "guest" else None]
    for guest_id in dict.fromkeys(g for g in guests if g):
        merge_guest(db, guest_id, grant.user_id)
    db.commit()
    user = db.get(User, grant.user_id)
    assert user is not None
    set_session_cookies(response, Learner(kind="user", id=user.id), settings)
    response.delete_cookie(RESTORE_COOKIE)
    return VerifyOut(user=user_out(user))


@router.delete("/restore", status_code=204)
def forget_restore(_csrf: Annotated[None, Csrf]) -> Response:
    """ "Keep it scheduled": forget the restore cookie. The deletion stays scheduled."""
    out = Response(status_code=204)
    out.delete_cookie(RESTORE_COOKIE)
    return out
