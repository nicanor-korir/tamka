"""The owner's admin console API (A-01; docs/05-API.md → Admin): `/v1/admin/*`.

Admins only, on every route: 401 without a session, 403 `forbidden_role` for anyone else (lead
reviewers included; they keep `/reviewer/applications`). Writes need the CSRF header. Admins see
whole email addresses here (docs/09); none is ever logged (the access log has the path only).

- `GET /status`: what's deployed (version, git sha, migration, newest eval and probe runs).
- `GET /overview`: content health per language.
- `GET /people`, `POST /roles/grant`, `POST /roles/revoke`: people and roles (CLI rules).
- `GET /role-events`: the append-only role audit log.
- `GET /reviewers`: reviewer quality (decisions, overturned approvals, last active).
- `GET /audio`, `POST /audio/transcode`: clips by source; old browser recordings → Opus.
"""

from __future__ import annotations

import threading
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from tamka.auth.roles import CurrentAdmin
from tamka.auth.session import AppSettings, Csrf, DbSession
from tamka.core.errors import ApiError
from tamka.storage import ObjectStore, get_object_store
from tamka.voice.transcode import Transcoder, get_transcoder

from . import audio, overview, people
from .schemas import (
    AudioPage,
    GrantIn,
    Overview,
    PeoplePage,
    ReviewersPage,
    RevokeIn,
    RoleChangeOut,
    RoleEventsPage,
    Status,
    TranscodeIn,
    TranscodeOut,
    TranscodeResultOut,
)

router = APIRouter(prefix="/v1/admin", tags=["admin"])

Store = Annotated[ObjectStore, Depends(get_object_store)]
Transcode = Annotated[Transcoder, Depends(get_transcoder)]
# One console transcode at a time per API process (another process skips the clips this one has
# claimed: `audio.transcode_clips` locks each row while it converts it).
_transcoding = threading.Lock()


@router.get("/status", response_model=Status)
def admin_status(_admin: CurrentAdmin, db: DbSession, settings: AppSettings) -> Status:
    return overview.status(db, settings)


@router.get("/overview", response_model=Overview)
def admin_overview(_admin: CurrentAdmin, db: DbSession) -> Overview:
    return overview.overview(db)


@router.get("/people", response_model=PeoplePage)
def admin_people(
    admin: CurrentAdmin,
    db: DbSession,
    q: Annotated[str, Query(max_length=254)] = "",
    role: Literal["", "reviewer", "lead", "admin"] = "",
    lang: Annotated[str, Query(max_length=16)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> PeoplePage:
    return people.list_people(
        db, admin.user_id, q=q, role=role, lang=lang, limit=limit, offset=offset
    )


@router.post("/roles/grant", response_model=RoleChangeOut)
def admin_grant(
    body: GrantIn, admin: CurrentAdmin, _csrf: Annotated[None, Csrf], db: DbSession
) -> RoleChangeOut:
    return people.grant(db, admin.user_id, body)


@router.post("/roles/revoke", response_model=RoleChangeOut)
def admin_revoke(
    body: RevokeIn, admin: CurrentAdmin, _csrf: Annotated[None, Csrf], db: DbSession
) -> RoleChangeOut:
    return people.revoke(db, admin.user_id, body)


@router.get("/role-events", response_model=RoleEventsPage)
def admin_role_events(
    _admin: CurrentAdmin,
    db: DbSession,
    lang: Annotated[str, Query(max_length=16)] = "",
    event: Literal["", "invited", "declined", "granted", "revoked"] = "",
    role: Literal["", "reviewer", "lead", "admin"] = "",
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> RoleEventsPage:
    return people.role_events(db, lang=lang, event=event, role=role, before=before, limit=limit)


@router.get("/reviewers", response_model=ReviewersPage)
def admin_reviewers(
    _admin: CurrentAdmin, db: DbSession, lang: Annotated[str, Query(max_length=16)] = ""
) -> ReviewersPage:
    return ReviewersPage(reviewers=people.reviewer_quality(db, lang))


@router.get("/audio", response_model=AudioPage)
def admin_audio(_admin: CurrentAdmin, db: DbSession) -> AudioPage:
    return audio.audio_page(db)


@router.post("/audio/transcode", response_model=TranscodeOut)
def admin_transcode(
    body: TranscodeIn,
    _admin: CurrentAdmin,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    store: Store,
    transcode: Transcode,
) -> TranscodeOut:
    if not _transcoding.acquire(blocking=False):
        raise ApiError(409, "transcode_running", "A transcode is running already. Try again soon.")
    try:
        results = audio.transcode_clips(
            db, store, transcode, dry_run=body.dry_run, limit=body.limit
        )
    finally:
        _transcoding.release()
    return TranscodeOut(
        results=[
            TranscodeResultOut(
                id=r.asset_id,
                outcome=r.outcome,
                old_key=r.old_key,
                new_key=r.new_key,
                old_bytes=r.old_bytes,
                new_bytes=r.new_bytes,
                reason=r.reason,
            )
            for r in results
        ],
        remaining=audio.count_not_opus(db),
    )
