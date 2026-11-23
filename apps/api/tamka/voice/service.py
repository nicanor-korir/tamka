"""Consent, recordings and the audit log behind the reviewer recorder (M7-08).

Rules (docs/09 → Voice recording (reviewers)):
- Nothing is uploaded without a current consent: 18 or over and training use (both required);
  open dataset and credit are optional. Consent rows are never deleted; withdrawing marks them.
- A recording is stored exactly as the browser made it (WebM/Opus, Ogg/Opus or MP4/AAC, checked by
  its magic bytes), as a `native` audio asset of the item, credited only if the reviewer chose
  credit. One recording per reviewer and item: recording again replaces it.
- Synthetic rows are kept, so deleting the native clip falls back to TTS; learners get the native
  clip first (`lessons.service.best_audio_by_item`).
- Deleting a recording removes the object and the row. Withdrawing consent deletes all of the
  reviewer's recordings. Every consent, upload and deletion is logged in `voice_events`.
- A recording is pinned to the item revision it was made for (`audio_assets.item_revision`).
  When the item gets a newer revision the clip is stale: learners don't get it (synthetic or no
  audio instead) until the recorder or a lead for the language confirms it still fits, which
  re-pins it and logs `recording_confirmed` (owner decision 2026-11-23). Recording again also
  replaces a stale clip.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from tamka.content.load import needs_audio
from tamka.models import (
    AGE_RANGES,
    AudioAsset,
    AudioSource,
    ExerciseType,
    Item,
    VoiceConsent,
    VoiceEvent,
)
from tamka.storage import IMMUTABLE_CACHE_CONTROL, ObjectStore, audio_key
from tamka.text import nfc

# Bump when the consent wording changes in a way that needs people to agree again.
CONSENT_VERSION = "voice-v1"
# ~10 s of browser audio is 15 to 160 KB depending on the codec; this leaves room and caps abuse.
MAX_RECORDING_BYTES = 512 * 1024
CREDIT_NAME_MAX = 80
DIALECT_MAX = 40


class VoiceError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class AudioFormat:
    content_type: str
    ext: str


# What browsers' MediaRecorder produces: Chrome/Firefox WebM (Opus), Firefox Ogg (Opus),
# Safari MP4 (AAC).
FORMATS: dict[str, AudioFormat] = {
    "audio/webm": AudioFormat("audio/webm", "webm"),
    "audio/ogg": AudioFormat("audio/ogg", "ogg"),
    "audio/mp4": AudioFormat("audio/mp4", "m4a"),
}


def sniff(data: bytes) -> str | None:
    """The container a file really is, from its first bytes."""
    if data[:4] == b"\x1a\x45\xdf\xa3":  # EBML header (WebM/Matroska)
        return "audio/webm"
    if data[:4] == b"OggS":
        return "audio/ogg"
    if len(data) >= 12 and data[4:8] == b"ftyp":  # ISO base media (MP4/M4A)
        return "audio/mp4"
    return None


def check_audio(content_type: str | None, data: bytes) -> AudioFormat:
    base = (content_type or "").split(";", 1)[0].strip().lower()
    fmt = FORMATS.get(base)
    if fmt is None:
        raise VoiceError(415, "unsupported_media_type", "Send audio/webm, audio/ogg or audio/mp4.")
    if not data:
        raise VoiceError(400, "invalid_audio", "The recording is empty.")
    if len(data) > MAX_RECORDING_BYTES:
        raise VoiceError(413, "recording_too_large", "That recording is too long. Keep it short.")
    if sniff(data) != base:
        raise VoiceError(400, "invalid_audio", f"That file isn't {base} audio.")
    return fmt


# ───────────── audit log ─────────────


def log(
    db: Session,
    user_id: uuid.UUID,
    kind: str,
    *,
    asset_id: uuid.UUID | None = None,
    item_id: str | None = None,
) -> None:
    db.add(VoiceEvent(user_id=user_id, kind=kind, asset_id=asset_id, item_id=item_id))


# ───────────── consent ─────────────


def current_consent(db: Session, user_id: uuid.UUID) -> VoiceConsent | None:
    return db.scalar(
        select(VoiceConsent)
        .where(VoiceConsent.user_id == user_id, VoiceConsent.withdrawn_at.is_(None))
        .order_by(VoiceConsent.created_at.desc(), VoiceConsent.id)
        .limit(1)
    )


def _clean(value: str | None, limit: int, field: str) -> str | None:
    if value is None:
        return None
    out = " ".join(nfc(value).split())
    if len(out) > limit:
        raise VoiceError(400, "validation_error", f"{field} is longer than {limit} characters.")
    return out or None


def give_consent(
    db: Session,
    user_id: uuid.UUID,
    *,
    adult: bool,
    training: bool,
    open_dataset: bool = False,
    credit: bool = False,
    credit_name: str | None = None,
    dialect: str | None = None,
    age_range: str | None = None,
) -> VoiceConsent:
    """Record a consent. Giving it again (e.g. to change the optional choices) adds a new row,
    which becomes the current one; earlier recordings keep the consent they were made under."""
    if not (adult and training):
        raise VoiceError(
            400,
            "consent_required",
            "Recording needs both required consents: 18 or over, and training use.",
        )
    if age_range is not None and age_range not in AGE_RANGES:
        raise VoiceError(400, "validation_error", f"age_range must be one of {list(AGE_RANGES)}.")
    name = _clean(credit_name, CREDIT_NAME_MAX, "credit_name") if credit else None
    if credit and name is None:
        raise VoiceError(400, "validation_error", "Give the name to credit, or untick credit.")
    consent = VoiceConsent(
        user_id=user_id,
        adult=True,
        training=True,
        open_dataset=open_dataset,
        credit=credit,
        credit_name=name,
        dialect=_clean(dialect, DIALECT_MAX, "dialect"),
        age_range=age_range,
        consent_version=CONSENT_VERSION,
    )
    db.add(consent)
    db.flush()
    log(db, user_id, "consent_given")
    return consent


def withdraw(db: Session, store: ObjectStore, user_id: uuid.UUID) -> int:
    """Delete every recording of the user (objects, rows), mark their consents withdrawn (and drop
    the credit name). Returns how many recordings were deleted. Safe to call twice."""
    assets = list(
        db.scalars(select(AudioAsset).where(AudioAsset.recorded_by == user_id).with_for_update())
    )
    for asset in assets:
        delete_recording(db, store, asset)
    consents = list(
        db.scalars(
            select(VoiceConsent).where(
                VoiceConsent.user_id == user_id, VoiceConsent.withdrawn_at.is_(None)
            )
        )
    )
    now = datetime.now(UTC)
    for consent in consents:
        consent.withdrawn_at, consent.credit_name = now, None
    if consents:
        log(db, user_id, "consent_withdrawn")
    db.flush()
    return len(assets)


# ───────────── recordings ─────────────


def item_needs_audio(item: Item) -> bool:
    return needs_audio({"type": item.type.value, "prompt": item.prompt})


def item_audio_text(item: Item) -> str | None:
    """What the item's audio says (NFC): listen_type → the first accepted answer; anything else
    with `prompt.audio` → the prompt text. Same rule as the TTS batch (tamka_ml.tts.targets)."""
    if not item_needs_audio(item):
        return None
    if item.type is ExerciseType.listen_type:
        accepted = item.answer.get("accepted") or []
        text = accepted[0] if accepted else None
    else:
        text = item.prompt.get("text")
    if not isinstance(text, str) or not nfc(text).strip():
        return None
    return nfc(text).strip()


def refresh_audio_status(db: Session, item: Item) -> None:
    """`items.audio_status` from the assets present (as the TTS registry does)."""
    db.flush()
    if not item_needs_audio(item):
        status = "not_needed"
    else:
        # A stale reviewer clip doesn't count (it isn't served).
        has = db.scalar(
            select(
                exists().where(
                    AudioAsset.item_id == item.id,
                    or_(
                        AudioAsset.item_revision.is_(None),
                        AudioAsset.item_revision == item.revision,
                    ),
                )
            )
        )
        status = "ready" if has else "missing"
    if item.audio_status != status:
        item.audio_status = status


def is_stale(asset: AudioAsset, item: Item) -> bool:
    """A reviewer clip recorded (or last confirmed) for an earlier revision of its item."""
    return asset.item_revision is not None and asset.item_revision != item.revision


def stale_recordings(db: Session, item: Item) -> list[AudioAsset]:
    """The item's reviewer clips recorded for an earlier revision, oldest first."""
    return list(
        db.scalars(
            select(AudioAsset)
            .where(
                AudioAsset.item_id == item.id,
                AudioAsset.recorded_by.is_not(None),
                AudioAsset.item_revision != item.revision,
            )
            .order_by(AudioAsset.created_at, AudioAsset.id)
        )
    )


def confirm_recording(db: Session, asset: AudioAsset, item: Item, by: uuid.UUID) -> bool:
    """Re-pin a stale clip to the item's current revision (the caller checks who may). Logged as
    `recording_confirmed` against the person who confirmed it. False if it was already current."""
    if not is_stale(asset, item):
        return False
    asset.item_revision = item.revision
    db.flush()
    log(db, by, "recording_confirmed", asset_id=asset.id, item_id=item.id)
    refresh_audio_status(db, item)
    return True


def own_recording(db: Session, user_id: uuid.UUID, item_id: str) -> AudioAsset | None:
    return db.scalar(
        select(AudioAsset).where(AudioAsset.recorded_by == user_id, AudioAsset.item_id == item_id)
    )


def save_recording(
    db: Session,
    store: ObjectStore,
    *,
    consent: VoiceConsent,
    item: Item,
    lang: str,
    fmt: AudioFormat,
    data: bytes,
) -> AudioAsset:
    """Store a reviewer's recording of `item`, replacing their previous one."""
    user_id = consent.user_id
    sha = hashlib.sha256(data).hexdigest()
    key = audio_key(lang, item.id, "native", sha, fmt.ext)
    previous = db.scalar(
        select(AudioAsset)
        .where(AudioAsset.recorded_by == user_id, AudioAsset.item_id == item.id)
        .with_for_update()
    )
    if previous is not None and previous.storage_key == key:
        # The same bytes again: nothing to store; for a stale clip it reads as a confirmation.
        confirm_recording(db, previous, item, user_id)
        return previous
    store.put(
        key,
        data,
        content_type=fmt.content_type,
        cache_control=IMMUTABLE_CACHE_CONTROL,
        metadata={"source": "native"},
    )
    if previous is not None:
        delete_recording(db, store, previous)
    asset = AudioAsset(
        item_id=item.id,
        source=AudioSource.native,
        storage_key=key,
        sha256=sha,
        speaker=consent.credit_name if consent.credit else None,
        recorded_by=user_id,
        consent_id=consent.id,
        item_revision=item.revision,
    )
    db.add(asset)
    db.flush()
    log(db, user_id, "recording_uploaded", asset_id=asset.id, item_id=item.id)
    refresh_audio_status(db, item)
    return asset


def delete_recording(db: Session, store: ObjectStore, asset: AudioAsset) -> None:
    """Delete the object (unless another row uses the same key) and the row, and log it against
    the person who recorded it."""
    assert asset.recorded_by is not None, "only reviewer recordings are deleted here"
    shared = db.scalar(
        select(
            exists().where(AudioAsset.storage_key == asset.storage_key, AudioAsset.id != asset.id)
        )
    )
    if not shared:
        store.delete(asset.storage_key)
    asset_id, item_id, user_id = asset.id, asset.item_id, asset.recorded_by
    db.delete(asset)
    db.flush()
    log(db, user_id, "recording_deleted", asset_id=asset_id, item_id=item_id)
    if item_id is not None:
        item = db.get(Item, item_id)
        if item is not None:
            refresh_audio_status(db, item)
