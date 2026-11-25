"""Reviewer applications (P7): leads and admins invite or decline people who offered to review.

docs/05-API.md → Reviewer applications; privacy: docs/09 → Reviewer interest.

- `GET /v1/reviewer/applications?lang=`: the sign-ups for the languages you lead (admins: every
  language), and the reviewers of those languages with how often their approvals were later
  rejected or corrected by someone else.
- `POST /v1/reviewer/applications/{id}/invite` `{role}`: creates or finds the account, grants
  `reviewer` for the language (`lead`: admins only) with the dialect or area they gave kept on
  the grant (A4, C-01: `reviewer_languages.area`), emails a one-time sign-in link that opens
  /reviewer with a welcome for new reviewers, logs `invited` and deletes the sign-up. If the email
  fails, the grant stays and so does the sign-up (`emailed: false`), so it can be sent again.
- `POST /v1/reviewer/applications/{id}/decline` `{send_email}`: optionally a polite email, then
  logs `declined` and deletes the sign-up.

Leads see an applicant's or reviewer's address masked (`wa•••@example.com`); admins see it whole.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime, timedelta
from typing import Annotated, Literal, cast
from urllib.parse import urlencode

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, aliased

from tamka.auth import grants
from tamka.auth.magic import create_magic_link
from tamka.auth.roles import CurrentReviewer, Reviewer
from tamka.auth.session import AppSettings, Csrf, DbSession
from tamka.core.errors import ApiError
from tamka.core.ratelimit import RateLimiter
from tamka.models import (
    DecisionKind,
    Language,
    ReviewDecision,
    ReviewerInterest,
    ReviewerLanguage,
    ReviewTask,
    User,
)
from tamka.trust import emails

router = APIRouter(prefix="/v1/reviewer/applications", tags=["trust"])

INVITE_LINK_TTL = timedelta(hours=72)
WELCOME_PATH = "/reviewer?welcome=1"
application_limiter = RateLimiter(limit=100, window_s=24 * 3600)
STATUS_ORDER = {"core": 0, "beta": 1, "coming_soon": 2}


def mask_email(email: str) -> str:
    """`wanjiru@example.com` → `wa•••@example.com`: how leads see applicants and reviewers."""
    local, _, domain = email.partition("@")
    keep = 1 if len(local) <= 2 else 2
    return f"{local[:keep]}•••@{domain}"


def managed_languages(reviewer: Reviewer) -> set[str] | None:
    """The languages whose applications `reviewer` may see: None = all (admin), else their leads.
    403 forbidden_role for a reviewer who leads nothing."""
    if reviewer.is_admin:
        return None
    if not reviewer.leads:
        raise ApiError(403, "forbidden_role", "Applications are for lead reviewers and admins.")
    return set(reviewer.leads)


def check_language(reviewer: Reviewer, lang: str) -> None:
    managed = managed_languages(reviewer)
    if managed is not None and lang not in managed:
        raise ApiError(403, "language_not_assigned", f"You're not a lead for {lang}.")


# ───────────── schemas ─────────────


class ApplicationLanguage(BaseModel):
    code: str
    name: str
    pending: int


Proficiency = Literal["native", "fluent"]


class Application(BaseModel):
    id: int
    lang: str
    email: str
    email_masked: bool
    proficiency: Proficiency | None
    dialect: str | None
    note: str | None
    can_record: bool
    created_at: datetime
    contacted_at: datetime | None
    already_reviewer: bool


class ReviewerAgreement(BaseModel):
    lang: str
    reviewer: str
    you: bool
    is_lead: bool
    approvals: int
    overturned: int


class ApplicationsPage(BaseModel):
    languages: list[ApplicationLanguage]
    can_invite_lead: bool
    applications: list[Application]
    reviewers: list[ReviewerAgreement]


class InviteIn(BaseModel):
    role: Literal["reviewer", "lead"] = "reviewer"


class InviteOut(BaseModel):
    id: int
    lang: str
    role: Literal["reviewer", "lead"]
    emailed: bool


class DeclineIn(BaseModel):
    send_email: bool = True


class DeclineOut(BaseModel):
    id: int
    lang: str
    emailed: bool


# ───────────── agreement ─────────────


Outcomes = dict[tuple[str, uuid.UUID], tuple[int, int]]


def approval_outcomes(db: Session, langs: list[str]) -> Outcomes:
    """(lang, reviewer) → (approvals, overturned): an approval is overturned when someone else
    later rejected the same item or word, or saved a correction of it, at the revision that was
    approved. A light signal for leads, not a verification rule."""
    d, t = aliased(ReviewDecision), aliased(ReviewTask)
    d2, t2 = aliased(ReviewDecision), aliased(ReviewTask)
    later = (
        select(d2.id)
        .join(t2, t2.id == d2.task_id)
        .where(
            d2.reviewer_id != d.reviewer_id,
            d2.decision.in_([DecisionKind.reject, DecisionKind.edit]),
            d2.item_revision == d.item_revision,
            d2.created_at > d.created_at,
            or_(
                and_(t.item_id.is_not(None), t2.item_id == t.item_id),
                and_(t.lexeme_id.is_not(None), t2.lexeme_id == t.lexeme_id),
            ),
        )
        .correlate(d, t)
        .exists()
    )
    rows = db.execute(
        select(t.lang, d.reviewer_id, later)
        .select_from(d)
        .join(t, t.id == d.task_id)
        .where(d.decision == DecisionKind.approve, t.lang.in_(langs))
    ).all()
    approvals: Counter[tuple[str, uuid.UUID]] = Counter()
    overturned: Counter[tuple[str, uuid.UUID]] = Counter()
    for lang, reviewer_id, was_overturned in rows:
        approvals[(lang, reviewer_id)] += 1
        if was_overturned:
            overturned[(lang, reviewer_id)] += 1
    return {key: (n, overturned[key]) for key, n in approvals.items()}


def reviewer_rows(db: Session, langs: list[str], me: Reviewer) -> list[ReviewerAgreement]:
    leads: dict[tuple[str, uuid.UUID], bool] = {}
    emails_by_id: dict[uuid.UUID, str] = {}
    for lang, user_id, email, is_lead in db.execute(
        select(ReviewerLanguage.lang, User.id, User.email, ReviewerLanguage.is_lead)
        .join(User, User.id == ReviewerLanguage.user_id)
        .where(ReviewerLanguage.lang.in_(langs))
    ):
        leads[(lang, user_id)] = leads.get((lang, user_id), False) or bool(is_lead)
        emails_by_id[user_id] = str(email or "")
    outcomes = approval_outcomes(db, langs)
    out = []
    for (lang, user_id), is_lead in leads.items():
        approvals, overturned = outcomes.get((lang, user_id), (0, 0))
        email = emails_by_id[user_id]
        out.append(
            ReviewerAgreement(
                lang=lang,
                reviewer=email if me.is_admin else mask_email(email),
                you=user_id == me.user_id,
                is_lead=is_lead,
                approvals=approvals,
                overturned=overturned,
            )
        )
    order = {code: i for i, code in enumerate(langs)}
    out.sort(key=lambda r: (order[r.lang], not r.is_lead, -r.approvals, r.reviewer))
    return out


# ───────────── routes ─────────────


@router.get("", response_model=ApplicationsPage)
def list_applications(
    reviewer: CurrentReviewer,
    db: DbSession,
    lang: Annotated[str, Query(max_length=16)] = "",
) -> ApplicationsPage:
    managed = managed_languages(reviewer)
    languages = sorted(
        (row for row in db.scalars(select(Language)) if managed is None or row.code in managed),
        key=lambda row: (STATUS_ORDER.get(row.status, 9), row.name),
    )
    if lang:
        check_language(reviewer, lang)
    shown = [lang] if lang else [row.code for row in languages]
    rows = db.scalars(
        select(ReviewerInterest)
        .where(ReviewerInterest.lang.in_([row.code for row in languages]))
        .order_by(ReviewerInterest.created_at, ReviewerInterest.id)
    ).all()
    pending = Counter(row.lang for row in rows)
    existing = {
        (str(email).lower(), code)
        for email, code in db.execute(
            select(User.email, ReviewerLanguage.lang)
            .join(ReviewerLanguage, ReviewerLanguage.user_id == User.id)
            .where(User.email.in_([row.email for row in rows]))
        )
    }
    return ApplicationsPage(
        languages=[
            ApplicationLanguage(code=row.code, name=row.name, pending=pending[row.code])
            for row in languages
        ],
        can_invite_lead=reviewer.is_admin,
        applications=[
            Application(
                id=row.id,
                lang=row.lang,
                email=row.email if reviewer.is_admin else mask_email(row.email),
                email_masked=not reviewer.is_admin,
                proficiency=cast(Proficiency | None, row.proficiency),
                dialect=row.dialect,
                note=row.note,
                can_record=row.can_record,
                created_at=row.created_at,
                contacted_at=row.contacted_at,
                already_reviewer=(row.email.lower(), row.lang) in existing,
            )
            for row in rows
            if row.lang in shown
        ],
        reviewers=reviewer_rows(db, shown, reviewer),
    )


def _application(db: Session, reviewer: Reviewer, application_id: int) -> ReviewerInterest:
    managed_languages(reviewer)  # 403 before anything about the sign-up is revealed
    row = db.get(ReviewerInterest, application_id, with_for_update=True)
    if row is None:
        raise ApiError(404, "application_not_found", "That sign-up was already handled.")
    check_language(reviewer, row.lang)
    if not application_limiter.allow(f"user:{reviewer.user_id}"):
        raise ApiError(429, "rate_limited", "That's a lot of applications for a day. Try tomorrow.")
    return row


def _language_name(db: Session, lang: str) -> str:
    language = db.get(Language, lang)
    return language.name if language is not None else lang


@router.post("/{application_id}/invite", response_model=InviteOut)
def invite(
    application_id: int,
    body: InviteIn,
    reviewer: CurrentReviewer,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
) -> InviteOut:
    if body.role == "lead" and not reviewer.is_admin:
        raise ApiError(403, "forbidden_role", "Only an admin can invite a lead reviewer.")
    row = _application(db, reviewer, application_id)
    email, lang, lead = row.email, row.lang, body.role == "lead"
    user = grants.find_or_create_user(db, email)
    grants.grant_reviewer(db, user, lang, lead=lead, area=row.dialect)
    token = create_magic_link(db, email, ttl=INVITE_LINK_TTL)
    db.commit()  # the role and the link exist before the email that points at them goes out

    web = settings.web_base_url.rstrip("/")
    link = f"{web}/auth/callback?{urlencode({'token': token, 'next': WELCOME_PATH})}"
    message = emails.invitation(
        email,
        lang_name=_language_name(db, lang),
        lead=lead,
        link=link,
        hours=int(INVITE_LINK_TTL.total_seconds() // 3600),
        web=web,
    )
    emailed = emails.send_soft(settings, message, "invitation")
    grants.log_role_event(
        db,
        "invited",
        body.role,
        lang=lang,
        user_id=user.id,
        actor_id=reviewer.user_id,
        emailed=emailed,
    )
    if emailed:
        # Contacted and onboarded: the account is the record now (docs/09 → Reviewer interest).
        stale = db.get(ReviewerInterest, application_id)
        if stale is not None:
            db.delete(stale)
    db.commit()
    return InviteOut(id=application_id, lang=lang, role=body.role, emailed=emailed)


@router.post("/{application_id}/decline", response_model=DeclineOut)
def decline(
    application_id: int,
    body: DeclineIn,
    reviewer: CurrentReviewer,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
) -> DeclineOut:
    row = _application(db, reviewer, application_id)
    email, lang = row.email, row.lang
    emailed = False
    if body.send_email:
        emailed = emails.send_soft(
            settings, emails.declined(email, _language_name(db, lang)), "declined"
        )
    grants.log_role_event(
        db,
        "declined",
        "reviewer",
        lang=lang,
        user_id=None,
        actor_id=reviewer.user_id,
        emailed=emailed,
    )
    db.delete(row)
    db.commit()
    return DeclineOut(id=application_id, lang=lang, emailed=emailed)
