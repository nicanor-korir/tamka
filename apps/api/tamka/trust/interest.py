"""Reviewer interest (owner decision 2026-11-23): someone offers to review a language.

`POST /v1/reviewer-interest` stores an email, a language and an optional note so the team can get
in touch about reviewing. That's personal data (docs/09 → Reviewer interest): it is used only to
contact the person about reviewing, kept until they're contacted or decline, never logged, and
listed or deleted with the admin CLI (`python -m tamka.admin interest ...`).
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert

from tamka.auth.magic import client_ip
from tamka.auth.session import AppSettings, Csrf, CurrentLearner, DbSession
from tamka.core.errors import ApiError
from tamka.core.ratelimit import RateLimiter
from tamka.models import Language, ReviewerInterest
from tamka.text import nfc

router = APIRouter(prefix="/v1", tags=["trust"])

interest_limiter = RateLimiter(limit=5, window_s=24 * 3600)
NOTE_MAX = 500
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class InterestIn(BaseModel):
    email: str = Field(max_length=254)
    lang: str = Field(max_length=16)
    note: str | None = Field(default=None, max_length=NOTE_MAX)
    consent: bool  # the form's "you may email me about reviewing" box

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


@router.post("/reviewer-interest", status_code=204)
def reviewer_interest(
    body: InterestIn,
    request: Request,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
) -> Response:
    """Record (or refresh) an offer to review `lang`. One row per email and language: sending the
    form again updates the note and keeps a single row."""
    if not body.consent:
        raise ApiError(400, "consent_required", "Tick the box so we may email you about reviewing.")
    if db.get(Language, body.lang) is None:
        raise ApiError(404, "language_not_found", f"Language {body.lang} does not exist")
    ip = client_ip(request, settings.trusted_proxy_hops)
    if not interest_limiter.allow(f"{learner.kind}:{learner.id}", f"ip:{ip}"):
        raise ApiError(429, "rate_limited", "Thanks, we already have your details. Try tomorrow.")
    stmt = insert(ReviewerInterest).values(email=body.email, lang=body.lang, note=body.note)
    db.execute(
        stmt.on_conflict_do_update(
            index_elements=[ReviewerInterest.email, ReviewerInterest.lang],
            set_={"note": stmt.excluded.note, "created_at": func.now()},
        )
    )
    db.commit()
    return Response(status_code=204)
