"""The owner's admin console API (A-01; docs/05-API.md → Admin): `/v1/admin/*`.

Admins only, on every route: 401 without a session, 403 `forbidden_role` for anyone else (lead
reviewers included; they keep `/reviewer/applications`). Writes need the CSRF header. Admins see
whole email addresses here (docs/09); none is ever logged (the access log has the path only).

- `GET /status`: what's deployed (version, git sha, migration, newest eval and probe runs) and
  when the nightly backup and review export last reported (A8, `ops_heartbeats`).
- `GET /overview`: content health per language.
- `GET /people`, `POST /roles/grant`, `POST /roles/revoke`: people and roles (CLI rules); a
  grant emails a sign-in link (A6), removing the last language removes the role (A7).
- `GET /role-events`: the append-only role audit log.
- `GET /reviewers`: reviewer quality (decisions, overturned approvals, last active).
- `GET /audio`, `POST /audio/transcode`: clips by source; old browser recordings → Opus.
- `POST /audio/studio-import`: a zip of studio takes → native word clips (R-11,
  `tamka.admin.studio`).
- `GET /deletions`, `POST /deletions/{user_id}/restore`: accounts scheduled for deletion (M8-03)
  and restoring one before its date.
"""

from __future__ import annotations

import threading
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

from tamka.account.deletion import GRACE, AccountNotFound, restore_account
from tamka.auth.roles import CurrentAdmin
from tamka.auth.session import AppSettings, Csrf, DbSession
from tamka.core.errors import ApiError
from tamka.models import User, UserRole, UserRoleGrant
from tamka.storage import ObjectStore, get_object_store
from tamka.voice.service import VoiceError
from tamka.voice.transcode import Transcoder, get_transcoder

from . import audio, overview, people, studio
from .schemas import (
    AudioPage,
    DeletionsPage,
    GrantIn,
    Overview,
    PeoplePage,
    RestoreOut,
    ReviewersPage,
    RevokeIn,
    RoleChangeOut,
    RoleEventsPage,
    ScheduledDeletion,
    Status,
    StudioClipOut,
    StudioImportOut,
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
# One studio import at a time per API process (each clip also locks its word's clips).
_importing = threading.Lock()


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
    body: GrantIn,
    admin: CurrentAdmin,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
) -> RoleChangeOut:
    return people.grant(db, admin.user_id, body, settings)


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
def admin_audio(admin: CurrentAdmin, db: DbSession) -> AudioPage:
    return audio.audio_page(db, admin.user_id)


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


async def raw_zip(request: Request) -> bytes:
    """The request body (a zip), read with the import's own cap (413 `zip_too_large`)."""
    too_large = ApiError(
        413, "zip_too_large", f"The zip is over {studio.MAX_ZIP_BYTES // (1024 * 1024)} MB."
    )
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > studio.MAX_ZIP_BYTES:
        raise too_large
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > studio.MAX_ZIP_BYTES:
            raise too_large
    return bytes(data)


@router.post("/audio/studio-import", response_model=StudioImportOut)
def admin_studio_import(
    admin: CurrentAdmin,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    store: Store,
    transcode: Transcode,
    data: Annotated[bytes, Depends(raw_zip)],
    replace_existing: bool = False,
) -> StudioImportOut:
    """Import a studio-clips zip (`python -m tamka_voices.studio export-clips`) as native word
    clips recorded by this admin. The body is the zip itself. `replace_existing=true` replaces
    other native clips of a word (by default such words are skipped)."""
    if not _importing.acquire(blocking=False):
        raise ApiError(409, "import_running", "An import is running already. Try again soon.")
    try:
        report = studio.import_zip(
            db,
            store,
            transcode,
            admin_id=admin.user_id,
            data=data,
            replace_existing=replace_existing,
        )
    except VoiceError as exc:
        db.rollback()
        raise ApiError(exc.status, exc.code, exc.message) from exc
    finally:
        _importing.release()
    return StudioImportOut(
        speaker=report.speaker,
        lang=report.lang,
        imported=report.count("imported"),
        replaced=report.count("replaced"),
        skipped=report.count("skipped"),
        phrases_created=sum(1 for r in report.results if r.created),
        results=[
            StudioClipOut(
                line_id=r.line_id,
                lexeme_id=r.lexeme_id,
                text=r.text,
                kind=r.kind,
                created=r.created,
                outcome=r.outcome,
                reason=r.reason,
                detail=r.detail,
            )
            for r in report.results
        ],
    )


# ───────────── account deletions (M8-03) ─────────────


@router.get("/deletions", response_model=DeletionsPage)
def admin_deletions(_admin: CurrentAdmin, db: DbSession, settings: AppSettings) -> DeletionsPage:
    """Accounts scheduled for deletion, soonest first, with the roles they held (kept until the
    deletion is final). Finalised ones aren't listed: the audit log shows them as "Deleted
    account"."""
    users = list(
        db.scalars(
            select(User)
            .where(User.deleted_at.is_(None), User.deletion_due_at.is_not(None))
            .order_by(User.deletion_due_at, User.id)
        )
    )
    roles: dict[uuid.UUID, set[str]] = {}
    for user_id, role in db.execute(
        select(UserRoleGrant.user_id, UserRoleGrant.role).where(
            UserRoleGrant.user_id.in_([u.id for u in users]),
            UserRoleGrant.role.in_((UserRole.reviewer, UserRole.admin)),
        )
    ):
        roles.setdefault(user_id, set()).add(role.value)
    return DeletionsPage(
        scheduled=[
            ScheduledDeletion(
                user_id=u.id,
                email=u.email,
                requested_at=u.deletion_requested_at,  # type: ignore[arg-type]
                due_at=u.deletion_due_at,  # type: ignore[arg-type]
                roles=sorted(roles.get(u.id, set())),  # type: ignore[arg-type]
            )
            for u in users
        ],
        final_action=settings.account_deletion_final_action,
        grace_days=GRACE.days,
    )


@router.post("/deletions/{user_id}/restore", response_model=RestoreOut)
def admin_restore(
    user_id: uuid.UUID, _admin: CurrentAdmin, _csrf: Annotated[None, Csrf], db: DbSession
) -> RestoreOut:
    """Restore an account scheduled for deletion (as the person can by signing in). `404
    user_not_found` for no account or a deletion already final."""
    try:
        restored = restore_account(db, user_id)
    except AccountNotFound as exc:
        db.rollback()
        raise ApiError(404, "user_not_found", "There's no such account to restore.") from exc
    db.commit()
    return RestoreOut(restored=restored)
