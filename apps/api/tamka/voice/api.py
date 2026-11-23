"""Reviewer recording routes (M7-08). docs/05-API.md → Voice (reviewer recordings).

Reviewers only, with the session cookie and the CSRF header on every change. The recording is the
raw request body (no multipart), Content-Type audio/webm, audio/ogg or audio/mp4.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tamka.auth.roles import CurrentReviewer
from tamka.auth.session import Csrf, DbSession
from tamka.core.errors import ApiError
from tamka.core.ratelimit import RateLimiter
from tamka.models import AudioAsset, Item, ReviewTask, VoiceConsent
from tamka.storage import ObjectStore, get_object_store
from tamka.trust.service import item_lang
from tamka.voice import service
from tamka.voice.service import MAX_RECORDING_BYTES, VoiceError

router = APIRouter(prefix="/v1", tags=["voice"])
Store = Annotated[ObjectStore, Depends(get_object_store)]

recording_limiter = RateLimiter(limit=200, window_s=24 * 3600)

AgeRange = Literal["18-24", "25-34", "35-44", "45-54", "55-64", "65+"]


def _error(exc: VoiceError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message)


# ───────────── schemas ─────────────


class ConsentIn(BaseModel):
    adult: bool = False  # 18 or over (required)
    training: bool = False  # training Tamka's speech models (required)
    open_dataset: bool = False  # an open dataset, CC BY 4.0, without a name
    credit: bool = False  # named as a contributor
    credit_name: str | None = Field(default=None, max_length=service.CREDIT_NAME_MAX)
    dialect: str | None = Field(default=None, max_length=service.DIALECT_MAX)
    age_range: AgeRange | None = None


class ConsentOut(BaseModel):
    id: uuid.UUID
    adult: bool
    training: bool
    open_dataset: bool
    credit: bool
    credit_name: str | None
    dialect: str | None
    age_range: str | None
    consent_version: str
    created_at: datetime


class ConsentStatus(BaseModel):
    consent: ConsentOut | None
    recordings: int  # your recordings in Tamka right now


class Withdrawn(BaseModel):
    deleted_recordings: int


class RecordingOut(BaseModel):
    id: uuid.UUID
    item_id: str
    url: str  # signed, 1 h
    content_type: str
    speaker: str | None  # the recorder's credit name if they chose credit, else null
    created_at: datetime
    item_revision: int | None  # the item revision it was recorded (or last confirmed) for
    # Recorded for an earlier version of the item: hidden from learners until it's confirmed.
    stale: bool = False


class VoiceInfo(BaseModel):
    """The recorder on an item task card."""

    needs_audio: bool
    text: str | None  # exactly what to read (the item's audio text), if it needs audio
    consent: bool  # you have a current consent
    recording: RecordingOut | None  # your recording of this item
    # Leads: other reviewers' clips of this item recorded for an earlier version, to confirm.
    earlier_version: list[RecordingOut] = Field(default_factory=list)


CONTENT_TYPES = {f.ext: f.content_type for f in service.FORMATS.values()}


def recording_out(store: ObjectStore, asset: AudioAsset, item: Item) -> RecordingOut:
    ext = asset.storage_key.rsplit(".", 1)[-1]
    assert asset.item_id is not None
    return RecordingOut(
        id=asset.id,
        item_id=asset.item_id,
        url=store.presigned_get_url(asset.storage_key),
        content_type=CONTENT_TYPES.get(ext, "audio/ogg"),
        speaker=asset.speaker,
        created_at=asset.created_at,
        item_revision=asset.item_revision,
        stale=service.is_stale(asset, item),
    )


def voice_info(
    db: Session, store: ObjectStore, user_id: uuid.UUID, item: Item, *, lead: bool = False
) -> VoiceInfo:
    """`lead`: the viewer is a lead for the item's language, so they may confirm other
    reviewers' clips recorded for an earlier version."""
    mine = service.own_recording(db, user_id, item.id)
    others = (
        [a for a in service.stale_recordings(db, item) if a.recorded_by != user_id] if lead else []
    )
    return VoiceInfo(
        needs_audio=service.item_needs_audio(item),
        text=service.item_audio_text(item),
        consent=service.current_consent(db, user_id) is not None,
        recording=recording_out(store, mine, item) if mine else None,
        earlier_version=[recording_out(store, a, item) for a in others],
    )


def _consent_out(c: VoiceConsent) -> ConsentOut:
    return ConsentOut(
        id=c.id,
        adult=c.adult,
        training=c.training,
        open_dataset=c.open_dataset,
        credit=c.credit,
        credit_name=c.credit_name,
        dialect=c.dialect,
        age_range=c.age_range,
        consent_version=c.consent_version,
        created_at=c.created_at,
    )


def _status(db: Session, user_id: uuid.UUID) -> ConsentStatus:
    consent = service.current_consent(db, user_id)
    count = db.scalar(
        select(func.count()).select_from(AudioAsset).where(AudioAsset.recorded_by == user_id)
    )
    return ConsentStatus(
        consent=_consent_out(consent) if consent else None, recordings=int(count or 0)
    )


# ───────────── consent ─────────────


@router.get("/reviewer/voice-consent", response_model=ConsentStatus)
def get_consent(reviewer: CurrentReviewer, db: DbSession) -> ConsentStatus:
    return _status(db, reviewer.user_id)


@router.post("/reviewer/voice-consent", response_model=ConsentStatus, status_code=201)
def give_consent(
    body: ConsentIn, reviewer: CurrentReviewer, _csrf: Annotated[None, Csrf], db: DbSession
) -> ConsentStatus:
    """Record consent to record. 400 consent_required unless `adult` and `training` are true."""
    try:
        service.give_consent(
            db,
            reviewer.user_id,
            adult=body.adult,
            training=body.training,
            open_dataset=body.open_dataset,
            credit=body.credit,
            credit_name=body.credit_name,
            dialect=body.dialect,
            age_range=body.age_range,
        )
    except VoiceError as exc:
        db.rollback()
        raise _error(exc) from exc
    db.commit()
    return _status(db, reviewer.user_id)


@router.delete("/reviewer/voice-consent", response_model=Withdrawn)
def withdraw_consent(
    reviewer: CurrentReviewer, _csrf: Annotated[None, Csrf], db: DbSession, store: Store
) -> Withdrawn:
    """Withdraw: delete every recording you made (files and rows) and mark your consent
    withdrawn. Idempotent."""
    deleted = service.withdraw(db, store, reviewer.user_id)
    db.commit()
    return Withdrawn(deleted_recordings=deleted)


# ───────────── recordings ─────────────


@dataclass(frozen=True)
class RawAudio:
    content_type: str | None
    data: bytes


async def raw_audio(request: Request) -> RawAudio:
    """The request body, read with a size cap (413 before reading more than the cap)."""
    too_large = ApiError(413, "recording_too_large", "That recording is too long. Keep it short.")
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > MAX_RECORDING_BYTES:
        raise too_large
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_RECORDING_BYTES:
            raise too_large
    return RawAudio(request.headers.get("content-type"), bytes(data))


@router.post("/reviewer/tasks/{task_id}/recording", response_model=RecordingOut, status_code=201)
def upload_recording(
    task_id: uuid.UUID,
    reviewer: CurrentReviewer,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    store: Store,
    audio: Annotated[RawAudio, Depends(raw_audio)],
) -> RecordingOut:
    task = db.get(ReviewTask, task_id)
    if task is None:
        raise ApiError(404, "task_not_found", "No such review task.")
    reviewer.check(task.lang)
    item = db.get(Item, task.item_id) if task.item_id else None
    if item is None or not service.item_needs_audio(item):
        raise ApiError(400, "audio_not_needed", "Only lesson items with audio can be recorded.")
    consent = service.current_consent(db, reviewer.user_id)
    if consent is None:
        raise ApiError(403, "consent_required", "Agree to the voice consent before recording.")
    try:
        fmt = service.check_audio(audio.content_type, audio.data)
    except VoiceError as exc:
        raise _error(exc) from exc
    if not recording_limiter.allow(f"user:{reviewer.user_id}"):
        raise ApiError(
            429, "rate_limited", "That's a lot of recordings today. Thank you! Try tomorrow."
        )
    asset = service.save_recording(
        db, store, consent=consent, item=item, lang=task.lang, fmt=fmt, data=audio.data
    )
    db.commit()
    return recording_out(store, asset, item)


@router.post("/reviewer/recordings/{asset_id}/confirm", response_model=RecordingOut)
def confirm_recording(
    asset_id: uuid.UUID,
    reviewer: CurrentReviewer,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    store: Store,
) -> RecordingOut:
    """A clip recorded for an earlier version of its item still fits the current text: pin it to
    the current revision so learners hear it again (owner decision 2026-11-23). The person who
    recorded it or a lead reviewer for the item's language. Already current: no change."""
    asset = db.get(AudioAsset, asset_id, with_for_update=True)
    if asset is None or asset.recorded_by is None or asset.item_id is None:
        raise ApiError(404, "recording_not_found", "No such recording.")
    item = db.get(Item, asset.item_id)
    if item is None:
        raise ApiError(404, "recording_not_found", "No such recording.")
    lang = item_lang(db, item.id)
    reviewer.check(lang)
    if asset.recorded_by != reviewer.user_id and lang not in reviewer.leads:
        raise ApiError(
            403,
            "not_your_recording",
            "Only the person who recorded it or a lead reviewer can confirm it.",
        )
    if not service.item_needs_audio(item):
        raise ApiError(400, "audio_not_needed", "This item has no audio any more.")
    service.confirm_recording(db, asset, item, reviewer.user_id)
    db.commit()
    return recording_out(store, asset, item)


@router.delete("/reviewer/recordings/{asset_id}", status_code=204)
def delete_recording(
    asset_id: uuid.UUID,
    reviewer: CurrentReviewer,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    store: Store,
) -> Response:
    """Delete one of your recordings (admins: anyone's). Learners fall back to synthetic audio."""
    asset = db.get(AudioAsset, asset_id, with_for_update=True)
    if asset is None or asset.recorded_by is None:
        raise ApiError(404, "recording_not_found", "No such recording.")
    if asset.recorded_by != reviewer.user_id and not reviewer.is_admin:
        raise ApiError(403, "not_your_recording", "You can only delete your own recordings.")
    service.delete_recording(db, store, asset)
    db.commit()
    return Response(status_code=204)
