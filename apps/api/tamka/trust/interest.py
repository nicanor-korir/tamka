"""Reviewer interest (owner decision 2026-11-23; P7): someone offers to review a language.

`POST /v1/reviewer-interest` stores an email, a language, how well they speak it, an optional
dialect or area, an optional note and whether they can record audio, so a lead or the owner can
invite or decline them on /reviewer/applications (`tamka.trust.applications`). That's personal
data (docs/09 → Reviewer interest): used only to contact the person about reviewing, kept until
they're invited or declined, never logged.

A new sign-up emails the applicant ("we got your offer", no links), REVIEWER_SIGNUP_NOTIFY (the
owner) and, since C-01 (A3; `REVIEWER_SIGNUP_NOTIFY_LEADS`, on by default), the language's lead
reviewers, after the response and failing soft: a provider error never loses a sign-up. Each
address gets one notice (deduplicated, case-insensitive); leads who aren't admins see the
applicant's email masked, as on /reviewer/applications (A1).
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, literal_column, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from tamka.auth.session import AppSettings, Csrf, CurrentLearner, DbSession
from tamka.core.errors import ApiError
from tamka.core.ratelimit import RateLimiter, client_ip
from tamka.core.settings import Settings
from tamka.models import Language, ReviewerInterest, ReviewerLanguage, User, UserRole, UserRoleGrant
from tamka.text import nfc
from tamka.trust import emails
from tamka.trust.applications import mask_email

router = APIRouter(prefix="/v1", tags=["trust"])

interest_limiter = RateLimiter(limit=5, window_s=24 * 3600)
NOTE_MAX = 500
DIALECT_MAX = 80
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SPACE = re.compile(r"\s+")


def _short_text(v: str | None) -> str | None:
    """NFC, whitespace collapsed and trimmed; empty → None."""
    if v is None:
        return None
    return _SPACE.sub(" ", nfc(v)).strip() or None


class InterestIn(BaseModel):
    email: str = Field(max_length=254)
    lang: str = Field(max_length=16)
    # P7: only native and fluent speakers review; the form declines anyone else in its copy.
    proficiency: Literal["native", "fluent"]
    dialect: str | None = Field(default=None, max_length=DIALECT_MAX * 2)
    note: str | None = Field(default=None, max_length=NOTE_MAX)
    can_record: bool = False
    consent: bool  # the form's "you may email me about reviewing" box
    # Honeypot: a field people never see. A bot that fills it gets a 204 and nothing is stored.
    website: str | None = Field(default=None, max_length=200)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = nfc(v).strip().lower()
        if not _EMAIL.match(v):
            raise ValueError("enter an email address like name@example.com")
        return v

    @field_validator("note")
    @classmethod
    def _note(cls, v: str | None) -> str | None:
        v = nfc(v).strip() if v is not None else None
        return v or None

    @field_validator("dialect")
    @classmethod
    def _dialect(cls, v: str | None) -> str | None:
        v = _short_text(v)
        if v is not None and len(v) > DIALECT_MAX:
            raise ValueError(f"keep the dialect or area to {DIALECT_MAX} characters")
        return v


def lead_recipients(db: Session, lang: str) -> list[tuple[str, bool]]:
    """(email, is_admin) of `lang`'s lead reviewers whose accounts are open (A3), one query.
    Never logged."""
    is_admin = (
        select(UserRoleGrant.user_id)
        .where(UserRoleGrant.user_id == User.id, UserRoleGrant.role == UserRole.admin)
        .exists()
    )
    rows = db.execute(
        select(User.email, is_admin)
        .join(ReviewerLanguage, ReviewerLanguage.user_id == User.id)
        .where(
            ReviewerLanguage.lang == lang,
            ReviewerLanguage.is_lead.is_(True),
            User.email.is_not(None),
            User.deleted_at.is_(None),
            User.deletion_due_at.is_(None),
        )
        .distinct()
    ).all()
    return sorted((str(email).lower(), bool(admin)) for email, admin in rows)


def notice_recipients(
    owners: list[str], leads: list[tuple[str, bool]], applicant: str
) -> list[tuple[str, bool]]:
    """(address, masked) for the sign-up notice: REVIEWER_SIGNUP_NOTIFY first (whole emails), then
    each lead once (masked unless they're an admin). Case-insensitive; never the applicant."""
    out: dict[str, bool] = {}
    for to in owners:
        out.setdefault(to.lower(), False)
    for to, admin in leads:
        out.setdefault(to.lower(), not admin)
    out.pop(applicant.lower(), None)
    return list(out.items())


def notify_new_signup(
    settings: Settings,
    *,
    email: str,
    lang: str,
    lang_name: str,
    proficiency: str | None,
    dialect: str | None,
    can_record: bool,
    note: str | None,
    leads: list[tuple[str, bool]] | None = None,
) -> None:
    """After the response: thank the applicant, tell REVIEWER_SIGNUP_NOTIFY and the language's
    leads (`leads`, from `lead_recipients`). Fails soft, one address at a time."""
    emails.send_soft(settings, emails.offer_received(email, lang_name), "offer_received")
    link = f"{settings.web_base_url.rstrip('/')}/reviewer/applications?lang={lang}"
    for to, masked in notice_recipients(settings.reviewer_signup_notify_list, leads or [], email):
        notice = emails.signup_notice(
            to,
            lang_name=lang_name,
            applicant=mask_email(email) if masked else email,
            proficiency=proficiency,
            dialect=dialect,
            can_record=can_record,
            note=note,
            link=link,
        )
        emails.send_soft(settings, notice, "signup_notice")


@router.post("/reviewer-interest", status_code=204)
def reviewer_interest(
    body: InterestIn,
    request: Request,
    background: BackgroundTasks,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
) -> Response:
    """Record (or refresh) an offer to review `lang`. One row per email and language: sending the
    form again updates it and keeps a single row; only a new row sends emails."""
    if not body.consent:
        raise ApiError(400, "consent_required", "Tick the box so we may email you about reviewing.")
    language = db.get(Language, body.lang)
    if language is None:
        raise ApiError(404, "language_not_found", f"Language {body.lang} does not exist")
    ip = client_ip(request, settings.trusted_proxy_hops)
    if not interest_limiter.allow(
        f"{learner.kind}:{learner.id}",
        f"ip:{ip}",
        f"email:{body.email}",
        limit=settings.reviewer_interest_per_day,
    ):
        raise ApiError(429, "rate_limited", "Thanks, we already have your details. Try tomorrow.")
    if body.website:
        return Response(status_code=204)  # honeypot: looks accepted, nothing is kept
    values = {
        "note": body.note,
        "proficiency": body.proficiency,
        "dialect": body.dialect,
        "can_record": body.can_record,
    }
    stmt = insert(ReviewerInterest).values(email=body.email, lang=body.lang, **values)
    inserted = db.scalar(
        stmt.on_conflict_do_update(
            index_elements=[ReviewerInterest.email, ReviewerInterest.lang],
            set_={**{k: stmt.excluded[k] for k in values}, "created_at": func.now()},
        ).returning(literal_column("(xmax = 0)"))  # true for a new row, false for an update
    )
    db.commit()
    if inserted:
        leads = lead_recipients(db, body.lang) if settings.reviewer_signup_notify_leads else []
        background.add_task(
            notify_new_signup,
            settings,
            email=body.email,
            lang=body.lang,
            lang_name=language.name,
            proficiency=body.proficiency,
            dialect=body.dialect,
            can_record=body.can_record,
            note=body.note,
            leads=leads,
        )
    return Response(status_code=204)
