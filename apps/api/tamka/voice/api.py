"""Reviewer recording routes (M7-08, P2). docs/05-API.md → Voice (reviewer recordings).

Reviewers only, with the session cookie and the CSRF header on every change. A recording is the
raw request body (no multipart), Content-Type audio/webm, audio/ogg or audio/mp4; it's stored as
Ogg Opus. Items and words can be recorded from a review task or from the "Needs audio" queue.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tamka.auth.roles import CurrentReviewer, Reviewer
from tamka.auth.session import Csrf, DbSession
from tamka.core.errors import ApiError
from tamka.core.ratelimit import RateLimiter
from tamka.models import AudioAsset, Item, Lexeme, ReviewTask, VoiceConsent
from tamka.storage import ObjectStore, get_object_store
from tamka.voice import needs, service
from tamka.voice.service import MAX_RECORDING_BYTES, Target, VoiceError
from tamka.voice.transcode import TranscodeError, Transcoder, get_transcoder

router = APIRouter(prefix="/v1", tags=["voice"])
Store = Annotated[ObjectStore, Depends(get_object_store)]
Transcode = Annotated[Transcoder, Depends(get_transcoder)]

recording_limiter = RateLimiter(limit=200, window_s=24 * 3600)

AgeRange = Literal["18-24", "25-34", "35-44", "45-54", "55-64", "65+"]
TRANSCODE_STATUS = {
    "invalid_audio": 400,
    "recording_too_long": 413,
    "transcoder_busy": 503,
    "transcoder_unavailable": 503,
}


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
    item_id: str | None  # an item recording ...
    lexeme_id: str | None = None  # ... or a word recording (P2)
    url: str  # signed, 1 h
    content_type: str
    speaker: str | None  # the recorder's credit name if they chose credit, else null
    created_at: datetime
    item_revision: int | None  # the item revision it was recorded (or last confirmed) for
    lexeme_revision: int | None = None  # the same for a word
    # Recorded for an earlier version of the item or word: hidden from learners until confirmed.
    stale: bool = False


ListenStatus = Literal["pending", "approved", "rejected"]
SHOWN_STATUS: dict[str, ListenStatus] = {
    "pending": "pending",
    "approved": "approved",
    "rejected": "rejected",
}


class ListenClip(BaseModel):
    """A synthetic draft for a listen check (P2): learners hear it only once it's approved."""

    id: uuid.UUID
    url: str  # signed, 1 h
    content_type: str
    speaker: str | None  # e.g. "Kakara (KalenjinAI), synthetic"
    status: ListenStatus
    sounds_right: int  # listen checks so far
    doesnt_sound_right: int
    created_at: datetime


class ServedClip(BaseModel):
    """What learners hear for this item or word now."""

    url: str
    source: Literal["native", "synthetic"]
    speaker: str | None


class VoiceInfo(BaseModel):
    """The recorder (and listen check) on an item or word card."""

    target: Literal["item", "lexeme"] = "item"
    target_id: str | None = None
    needs_audio: bool
    text: str | None  # exactly what to read (the item's audio text or the word), if any
    consent: bool  # you have a current consent
    recording: RecordingOut | None  # your recording of this item or word
    # Leads: other reviewers' clips of this target recorded for an earlier version, to confirm.
    earlier_version: list[RecordingOut] = Field(default_factory=list)
    # The newest synthetic draft, where reviewers may approve synthetic audio (Nandi).
    listen: ListenClip | None = None
    served: ServedClip | None = None
    # A word: lesson items that say exactly the word, so its recording plays for them too.
    covers: int = 0


def content_type_of(key: str) -> str:
    ext = key.rsplit(".", 1)[-1]
    if ext == "opus":
        return "audio/ogg; codecs=opus"
    return {f.ext: f.content_type for f in service.FORMATS.values()}.get(ext, "audio/ogg")


def recording_out(store: ObjectStore, asset: AudioAsset, target: Target) -> RecordingOut:
    return RecordingOut(
        id=asset.id,
        item_id=asset.item_id,
        lexeme_id=asset.lexeme_id,
        url=store.presigned_get_url(asset.storage_key),
        content_type=content_type_of(asset.storage_key),
        speaker=asset.speaker,
        created_at=asset.created_at,
        item_revision=asset.item_revision,
        lexeme_revision=asset.lexeme_revision,
        stale=service.is_stale(asset, target),
    )


def listen_out(db: Session, store: ObjectStore, asset: AudioAsset) -> ListenClip:
    yes, no = service.ratings_count(db, asset.id)
    status = SHOWN_STATUS.get(asset.listen_status or "")
    if status is None:
        raise ApiError(404, "clip_not_found", "No such synthetic clip.")
    return ListenClip(
        id=asset.id,
        url=store.presigned_get_url(asset.storage_key),
        content_type=content_type_of(asset.storage_key),
        speaker=asset.speaker,
        status=status,
        sounds_right=yes,
        doesnt_sound_right=no,
        created_at=asset.created_at,
    )


def _served(db: Session, store: ObjectStore, target: Target) -> ServedClip | None:
    from tamka.voice.clips import best_audio_by_item, best_audio_by_lexeme

    best = (
        best_audio_by_item(db, [target.id], native_only=False)
        if target.kind == "item"
        else best_audio_by_lexeme(db, [target.id], native_only=False)
    ).get(target.id)
    if best is None:
        return None
    return ServedClip(
        url=store.presigned_get_url(best.storage_key),
        source=best.source.value,
        speaker=best.speaker,
    )


def voice_info(
    db: Session,
    store: ObjectStore,
    user_id: uuid.UUID,
    target: Target,
    *,
    lead: bool = False,
    served: bool = False,
) -> VoiceInfo:
    """`lead`: the viewer is a lead for the language, so they may confirm other reviewers'
    clips recorded for an earlier version. `served`: include what learners hear now."""
    from tamka.voice.clips import items_using_word

    mine = service.own_recording(db, user_id, target)
    others = (
        [a for a in service.stale_recordings(db, target) if a.recorded_by != user_id]
        if lead
        else []
    )
    draft = service.listen_clip(db, target)
    covers = 0
    if target.kind == "lexeme":
        lexeme = db.get(Lexeme, target.id)
        covers = len(items_using_word(db, lexeme)) if lexeme else 0
    return VoiceInfo(
        target=target.kind,
        target_id=target.id,
        needs_audio=target.needs_audio,
        text=target.text,
        consent=service.current_consent(db, user_id) is not None,
        recording=recording_out(store, mine, target) if mine else None,
        earlier_version=[recording_out(store, a, target) for a in others],
        listen=listen_out(db, store, draft) if draft else None,
        served=_served(db, store, target) if served else None,
        covers=covers,
    )


def item_voice_info(
    db: Session, store: ObjectStore, user_id: uuid.UUID, item: Item, *, lead: bool = False
) -> VoiceInfo:
    return voice_info(db, store, user_id, service.item_target(db, item), lead=lead)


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


def _item_target(db: Session, reviewer: Reviewer, item_id: str) -> Target:
    item = db.get(Item, item_id)
    if item is None:
        raise ApiError(404, "item_not_found", "No such item.")
    target = service.item_target(db, item)
    reviewer.check(target.lang)
    return target


def _lexeme_target(db: Session, reviewer: Reviewer, lexeme_id: str) -> Target:
    lexeme = db.get(Lexeme, lexeme_id)
    if lexeme is None:
        raise ApiError(404, "lexeme_not_found", "No such word.")
    reviewer.check(lexeme.lang)
    return service.lexeme_target(lexeme)


def _record(
    db: Session,
    store: ObjectStore,
    transcode: Transcoder,
    reviewer: Reviewer,
    target: Target,
    audio: RawAudio,
) -> RecordingOut:
    if not target.needs_audio:
        raise ApiError(400, "audio_not_needed", "Only lesson items with audio can be recorded.")
    consent = service.current_consent(db, reviewer.user_id)
    if consent is None:
        raise ApiError(403, "consent_required", "Agree to the voice consent before recording.")
    try:
        service.check_audio(audio.content_type, audio.data)
    except VoiceError as exc:
        raise _error(exc) from exc
    container = service.sniff(audio.data)
    assert container is not None  # check_audio made sure
    if not recording_limiter.allow(f"user:{reviewer.user_id}"):
        raise ApiError(
            429, "rate_limited", "That's a lot of recordings today. Thank you! Try tomorrow."
        )
    try:
        clip = transcode(audio.data, container)
    except TranscodeError as exc:
        raise ApiError(TRANSCODE_STATUS.get(exc.code, 400), exc.code, exc.message) from exc
    asset = service.save_recording(db, store, consent=consent, target=target, clip=clip)
    db.commit()
    return recording_out(store, asset, target)


@router.post("/reviewer/tasks/{task_id}/recording", response_model=RecordingOut, status_code=201)
def upload_recording(
    task_id: uuid.UUID,
    reviewer: CurrentReviewer,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    store: Store,
    transcode: Transcode,
    audio: Annotated[RawAudio, Depends(raw_audio)],
) -> RecordingOut:
    """Record the task's item, or its word for a word task (P2)."""
    task = db.get(ReviewTask, task_id)
    if task is None:
        raise ApiError(404, "task_not_found", "No such review task.")
    reviewer.check(task.lang)
    if task.item_id is not None:
        target = _item_target(db, reviewer, task.item_id)
    elif task.lexeme_id is not None:
        target = _lexeme_target(db, reviewer, task.lexeme_id)
    else:
        raise ApiError(400, "audio_not_needed", "Only lesson items with audio can be recorded.")
    return _record(db, store, transcode, reviewer, target, audio)


@router.post("/reviewer/items/{item_id}/recording", response_model=RecordingOut, status_code=201)
def upload_item_recording(
    item_id: Annotated[str, Path(max_length=128)],
    reviewer: CurrentReviewer,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    store: Store,
    transcode: Transcode,
    audio: Annotated[RawAudio, Depends(raw_audio)],
) -> RecordingOut:
    """Record a lesson item from the "Needs audio" queue (no review task needed)."""
    target = _item_target(db, reviewer, item_id)
    return _record(db, store, transcode, reviewer, target, audio)


@router.post(
    "/reviewer/lexemes/{lexeme_id}/recording", response_model=RecordingOut, status_code=201
)
def upload_lexeme_recording(
    lexeme_id: Annotated[str, Path(max_length=128)],
    reviewer: CurrentReviewer,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    store: Store,
    transcode: Transcode,
    audio: Annotated[RawAudio, Depends(raw_audio)],
) -> RecordingOut:
    """Record a word (P2). Items that say exactly the word play this clip too."""
    target = _lexeme_target(db, reviewer, lexeme_id)
    return _record(db, store, transcode, reviewer, target, audio)


@router.get("/reviewer/items/{item_id}/voice", response_model=VoiceInfo)
def item_voice(
    item_id: Annotated[str, Path(max_length=128)],
    reviewer: CurrentReviewer,
    db: DbSession,
    store: Store,
) -> VoiceInfo:
    """The recorder and listen check for an item in the "Needs audio" queue."""
    target = _item_target(db, reviewer, item_id)
    lead = target.lang in reviewer.leads
    return voice_info(db, store, reviewer.user_id, target, lead=lead, served=True)


@router.get("/reviewer/lexemes/{lexeme_id}/voice", response_model=VoiceInfo)
def lexeme_voice(
    lexeme_id: Annotated[str, Path(max_length=128)],
    reviewer: CurrentReviewer,
    db: DbSession,
    store: Store,
) -> VoiceInfo:
    """The recorder and listen check for a word."""
    target = _lexeme_target(db, reviewer, lexeme_id)
    lead = target.lang in reviewer.leads
    return voice_info(db, store, reviewer.user_id, target, lead=lead, served=True)


def _clip_target(db: Session, asset_id: uuid.UUID, missing: str) -> tuple[AudioAsset, Target]:
    asset = db.get(AudioAsset, asset_id, with_for_update=True)
    target = service.target_of(db, asset) if asset is not None else None
    if asset is None or target is None:
        raise ApiError(404, missing, "No such recording.")
    return asset, target


@router.post("/reviewer/recordings/{asset_id}/confirm", response_model=RecordingOut)
def confirm_recording(
    asset_id: uuid.UUID,
    reviewer: CurrentReviewer,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    store: Store,
) -> RecordingOut:
    """A clip recorded for an earlier version of its item or word still fits the current text:
    pin it to the current revision so learners hear it again (owner decision 2026-11-23). The
    person who recorded it or a lead reviewer for the language. Already current: no change."""
    asset, target = _clip_target(db, asset_id, "recording_not_found")
    if asset.recorded_by is None:
        raise ApiError(404, "recording_not_found", "No such recording.")
    reviewer.check(target.lang)
    if asset.recorded_by != reviewer.user_id and target.lang not in reviewer.leads:
        raise ApiError(
            403,
            "not_your_recording",
            "Only the person who recorded it or a lead reviewer can confirm it.",
        )
    if not target.needs_audio:
        raise ApiError(400, "audio_not_needed", "This item has no audio any more.")
    service.confirm_recording(db, asset, target, reviewer.user_id)
    db.commit()
    return recording_out(store, asset, target)


@router.delete("/reviewer/recordings/{asset_id}", status_code=204)
def delete_recording(
    asset_id: uuid.UUID,
    reviewer: CurrentReviewer,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    store: Store,
) -> Response:
    """Delete one of your recordings (admins: anyone's). Learners fall back to an approved
    synthetic clip, if there is one."""
    asset = db.get(AudioAsset, asset_id, with_for_update=True)
    if asset is None or asset.recorded_by is None:
        raise ApiError(404, "recording_not_found", "No such recording.")
    if asset.recorded_by != reviewer.user_id and not reviewer.is_admin:
        raise ApiError(403, "not_your_recording", "You can only delete your own recordings.")
    service.delete_recording(db, store, asset)
    db.commit()
    return Response(status_code=204)


# ───────────── listen checks (P2) ─────────────


class ListenIn(BaseModel):
    verdict: Literal["sounds_right", "doesnt_sound_right"]
    note: str | None = Field(default=None, max_length=service.NOTE_MAX)


@router.post("/reviewer/clips/{asset_id}/listen", response_model=ListenClip)
def listen_check(
    asset_id: uuid.UUID,
    body: ListenIn,
    reviewer: CurrentReviewer,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    store: Store,
) -> ListenClip:
    """A reviewer of the clip's language listened to a synthetic draft: "Sounds right" approves
    it (learners hear it, labelled "Synthetic voice"); "Doesn't sound right" rejects it. Every
    check is stored as a human audio rating."""
    asset, target = _clip_target(db, asset_id, "clip_not_found")
    reviewer.check(target.lang)
    try:
        service.rate_clip(db, asset, target, reviewer.user_id, body.verdict, body.note)
    except VoiceError as exc:
        db.rollback()
        raise _error(exc) from exc
    db.commit()
    return listen_out(db, store, asset)


# ───────────── the "Needs audio" queue (P2) ─────────────


class LanguageAudioOut(BaseModel):
    lang: str
    name: str
    words: int  # verified words
    words_native: int  # ... with native audio
    items: int  # verified lesson items with audio
    items_native: int
    drafts_to_check: int  # synthetic drafts waiting for a listen check


class NeedsAudioOut(BaseModel):
    kind: Literal["item", "lexeme"]
    id: str
    lang: str
    text: str  # what to read
    gloss_en: str | None
    covers: int  # a word: lesson items that play its clip
    served: Literal["synthetic"] | None  # what learners hear now (never native here)
    listen: ListenStatus | None  # the newest synthetic draft


class NeedsAudioPage(BaseModel):
    languages: list[LanguageAudioOut]
    targets: list[NeedsAudioOut]
    total: int  # targets before `limit`


@router.get("/reviewer/needs-audio", response_model=NeedsAudioPage)
def needs_audio(
    reviewer: CurrentReviewer,
    db: DbSession,
    lang: Annotated[str | None, Query(max_length=16)] = None,
    kind: Literal["item", "lexeme"] | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> NeedsAudioPage:
    """Verified words and lesson items in your languages without native audio, Nandi first,
    then course order; with per-language counts ("12 of 100 words have native audio")."""
    if lang is not None:
        reviewer.check(lang)
        langs = [lang]
    else:
        langs = sorted(reviewer.languages)
    result = needs.overview(db, langs)
    targets = [t for t in result.targets if kind is None or t.kind == kind]
    return NeedsAudioPage(
        languages=[LanguageAudioOut(**vars(c)) for c in result.languages],
        targets=[
            NeedsAudioOut(
                kind=t.kind,
                id=t.id,
                lang=t.lang,
                text=t.text,
                gloss_en=t.gloss_en,
                covers=len(t.covers),
                served="synthetic" if t.served is not None else None,
                listen=SHOWN_STATUS.get(t.listen.listen_status or "") if t.listen else None,
            )
            for t in targets[:limit]
        ],
        total=len(targets),
    )
