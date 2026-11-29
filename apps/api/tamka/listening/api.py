"""Listening tests (R-13, owner decision 14; docs/05-API.md → Admin → Listening tests, Listen).

Admin (`/v1/admin/listening/*`, admins only, CSRF on writes):

- `GET /v1/admin/listening`: the tests, newest first.
- `POST /v1/admin/listening`: upload a bundle (the body is the zip, `tamka-listening/1`).
- `GET /v1/admin/listening/{test_id}`: the test, its invites and results (n, Wilson 95% CI).
- `POST /v1/admin/listening/{test_id}/invites`: up to 10 invite links, shown once.
- `POST /v1/admin/listening/{test_id}/invites/{invite_id}/revoke`, `POST .../close`.

Listener (`/v1/listen/{token}`, no account; the token is the credential, so these need no
session and the answer POST no CSRF header, like `/auth/verify`): `GET` the pairs with signed clip
URLs, `POST .../answers` one answer. Unknown, expired, revoked and closed links: `404
invite_not_found`. Rate-limited per IP.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from tamka.auth.roles import CurrentAdmin
from tamka.auth.session import AppSettings, Csrf, DbSession
from tamka.core.errors import ApiError
from tamka.core.ratelimit import RateLimiter, client_ip
from tamka.models import ListeningTest
from tamka.storage import ObjectStore, get_object_store

from . import service

admin_router = APIRouter(prefix="/v1/admin/listening", tags=["admin"])
listen_router = APIRouter(prefix="/v1/listen", tags=["listen"])

Store = Annotated[ObjectStore, Depends(get_object_store)]

# Per IP: a listener's page loads and answers (300 pairs answered twice fits), and a cap on
# guessing tokens (256 bits: guessing is hopeless anyway).
listen_limiter = RateLimiter(limit=900, window_s=3600)


# ───────────── schemas ─────────────


class TestSummary(BaseModel):
    id: uuid.UUID
    lang: str
    title: str
    status: Literal["open", "closed"]
    created_at: datetime
    closed_at: datetime | None
    pairs: int
    invites: int
    active_invites: int
    listeners: int  # invites that answered at least one pair


class TestsPage(BaseModel):
    tests: list[TestSummary]
    max_mb: int
    max_pairs: int
    max_invites: int


class InviteRow(BaseModel):
    id: uuid.UUID
    label: str
    status: Literal["active", "expired", "revoked", "closed"]
    created_at: datetime
    expires_at: datetime
    first_seen_at: datetime | None
    answered: int


class Rate(BaseModel):
    n: int  # listeners who answered (unsure included)
    spotted: int  # picked the real take
    fooled: int  # picked the synthetic clip
    unsure: int
    spotted_rate: float | None  # spotted / (spotted + fooled)
    ci_low: float | None  # Wilson 95%
    ci_high: float | None


class PairResult(Rate):
    id: uuid.UUID
    pair_key: str
    text: str
    system: str


class SystemResult(Rate):
    system: str
    pairs: int


class Results(BaseModel):
    listeners: int
    pairs: list[PairResult]
    systems: list[SystemResult]


class TestDetail(BaseModel):
    test: TestSummary
    invites: list[InviteRow]
    results: Results


class InvitesIn(BaseModel):
    count: int = Field(default=5, ge=1, le=service.INVITES_PER_REQUEST)
    expires_days: int = Field(default=service.EXPIRY_DEFAULT_DAYS, ge=1, le=service.EXPIRY_MAX_DAYS)


class NewInvite(BaseModel):
    id: uuid.UUID
    label: str
    url: str  # shown once: only the token's hash is stored
    expires_at: datetime


class InvitesOut(BaseModel):
    invites: list[NewInvite]


class ListenPair(BaseModel):
    id: uuid.UUID
    text: str
    a_url: str
    b_url: str
    picked: Literal["A", "B", "unsure"] | None


class ListenPage(BaseModel):
    title: str
    lang: str
    expires_at: datetime
    pairs: list[ListenPair]
    answered: int
    total: int


class AnswerIn(BaseModel):
    pair_id: uuid.UUID
    picked: Literal["A", "B", "unsure"]


class AnswerOut(BaseModel):
    answered: int
    total: int


# ───────────── admin ─────────────


def _summary(db: DbSession, test: ListeningTest) -> TestSummary:
    return TestSummary.model_validate(service.summary(db, test))


@admin_router.get("", response_model=TestsPage)
def list_tests(_admin: CurrentAdmin, db: DbSession) -> TestsPage:
    tests = db.scalars(
        select(ListeningTest).order_by(ListeningTest.created_at.desc(), ListeningTest.id)
    )
    return TestsPage(
        tests=[_summary(db, t) for t in tests],
        max_mb=service.MAX_BUNDLE_BYTES // (1024 * 1024),
        max_pairs=service.MAX_PAIRS,
        max_invites=service.INVITES_PER_REQUEST,
    )


async def raw_bundle(request: Request) -> bytes:
    """The request body (a zip), read with the bundle's own cap (413 `bundle_too_large`)."""
    too_large = ApiError(413, "bundle_too_large", "The bundle is over 96 MB.")
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > service.MAX_BUNDLE_BYTES:
        raise too_large
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > service.MAX_BUNDLE_BYTES:
            raise too_large
    return bytes(data)


@admin_router.post("", response_model=TestSummary)
def upload_test(
    admin: CurrentAdmin,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    store: Store,
    data: Annotated[bytes, Depends(raw_bundle)],
) -> TestSummary:
    """Upload a listening-test bundle (`eval_voice --bundle`). The body is the zip itself."""
    test = service.create_test(db, store, admin_id=admin.user_id, data=data)
    return _summary(db, test)


@admin_router.get("/{test_id}", response_model=TestDetail)
def test_detail(test_id: uuid.UUID, _admin: CurrentAdmin, db: DbSession) -> TestDetail:
    test = service.get_test(db, test_id)
    return TestDetail(
        test=_summary(db, test),
        invites=[InviteRow.model_validate(i) for i in service.invites_of(db, test)],
        results=Results.model_validate(service.results(db, test)),
    )


@admin_router.post("/{test_id}/invites", response_model=InvitesOut)
def create_invites(
    test_id: uuid.UUID,
    body: InvitesIn,
    _admin: CurrentAdmin,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
) -> InvitesOut:
    """New invite links. Each link is in this response only: copy it now."""
    test = service.get_test(db, test_id)
    made = service.create_invites(db, test, body.count, body.expires_days)
    base = settings.web_base_url.rstrip("/")
    return InvitesOut(
        invites=[
            NewInvite(
                id=invite.id,
                label=invite.label,
                url=f"{base}/listen/{token}",
                expires_at=invite.expires_at,
            )
            for invite, token in made
        ]
    )


@admin_router.post("/{test_id}/invites/{invite_id}/revoke", response_model=InviteRow)
def revoke_invite(
    test_id: uuid.UUID,
    invite_id: uuid.UUID,
    _admin: CurrentAdmin,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
) -> InviteRow:
    test = service.get_test(db, test_id)
    invite = service.revoke_invite(db, test, invite_id)
    row = next(i for i in service.invites_of(db, test) if i["id"] == invite.id)
    return InviteRow.model_validate(row)


@admin_router.post("/{test_id}/close", response_model=TestSummary)
def close_test(
    test_id: uuid.UUID, _admin: CurrentAdmin, _csrf: Annotated[None, Csrf], db: DbSession
) -> TestSummary:
    """Close the test: every invite link stops working; the results stay."""
    test = service.get_test(db, test_id)
    service.close_test(db, test)
    return _summary(db, test)


class DeletedOut(BaseModel):
    deleted_clips: int


@admin_router.delete("/{test_id}", response_model=DeletedOut)
def delete_test(
    test_id: uuid.UUID,
    _admin: CurrentAdmin,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    store: Store,
) -> DeletedOut:
    """Delete the test with its answers and its clips in storage (e.g. a speaker withdrew)."""
    test = service.get_test(db, test_id)
    return DeletedOut(deleted_clips=service.delete_test(db, store, test))


# ───────────── listeners ─────────────


def _limit(request: Request, settings: AppSettings) -> None:
    ip = client_ip(request, settings.trusted_proxy_hops)
    if not listen_limiter.allow(f"ip:{ip}"):
        raise ApiError(429, "rate_limited", "Too many requests. Try again in a while.")


Limited = Depends(_limit)


@listen_router.get("/{token}", response_model=ListenPage)
def listen_page(
    token: str, _limited: Annotated[None, Limited], db: DbSession, store: Store
) -> ListenPage:
    """The listener's pairs, in their own order, with clip URLs valid for 15 minutes."""
    invite, test = service.open_invite(db, token)
    return ListenPage.model_validate(service.listener_view(db, store, invite, test))


@listen_router.post("/{token}/answers", response_model=AnswerOut)
def listen_answer(
    token: str, body: AnswerIn, _limited: Annotated[None, Limited], db: DbSession
) -> AnswerOut:
    """Save one answer (answering the same pair again replaces it)."""
    invite, test = service.open_invite(db, token)
    answered, total = service.answer(db, invite, test, body.pair_id, body.picked)
    return AnswerOut(answered=answered, total=total)
