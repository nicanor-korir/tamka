"""Consent, recordings, listen checks and the audit log behind the reviewer desk (M7-08, P2).

Rules (docs/09 → Voice recording (reviewers); docs/05 → Voice):
- Nothing is uploaded without a current consent: 18 or over and training use (both required);
  open dataset and credit are optional. Consent rows are never deleted; withdrawing marks them.
- A recording is a lesson item's audio or a word (P2). The browser's file (WebM/Opus, Ogg/Opus
  or MP4/AAC, checked by its magic bytes) is transcoded to Ogg Opus 24 kbps mono
  (`tamka.voice.transcode`) and stored as a `native` clip of the item or word, credited only if
  the reviewer chose credit. One recording per reviewer and item (or word): recording again
  replaces it.
- Learners hear native first, then a synthetic clip a reviewer approved, else nothing
  (`tamka.voice.clips`). A word's clip also plays for items that say exactly the word.
- Deleting a recording removes the object and the row. Withdrawing consent deletes all of the
  reviewer's recordings. Every consent, upload, deletion and confirmation is logged in
  `voice_events`.
- A recording is pinned to the revision of its item (`item_revision`) or word
  (`lexeme_revision`). When that gets a newer revision the clip is stale: learners don't get it
  until the recorder or a lead for the language confirms it still fits, which re-pins it and logs
  `recording_confirmed` (owner decision 2026-11-23). Recording again also replaces a stale clip.
- Listen checks (P2, owner 2026-11-24): a synthetic draft (Kakara, Nandi) is `pending` until a
  reviewer of its language says "Sounds right" (`approved`: learners may hear it, labelled
  "Synthetic voice") or "Doesn't sound right" (`rejected`). Every check is an append-only
  `audio_ratings` row: Tamka's human audio ratings.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import ColumnElement, exists, func, select
from sqlalchemy.orm import Session

from tamka.models import (
    AGE_RANGES,
    AudioAsset,
    AudioRating,
    AudioSource,
    Item,
    Lexeme,
    VoiceConsent,
    VoiceEvent,
)
from tamka.storage import IMMUTABLE_CACHE_CONTROL, ObjectStore, audio_key
from tamka.text import nfc
from tamka.trust.service import item_lang
from tamka.voice.clips import (
    item_audio_text,
    refresh_audio_status,
    refresh_word_items,
)
from tamka.voice.transcode import OPUS_CONTENT_TYPE, OPUS_EXT, OpusClip

# Bump when the consent wording changes in a way that needs people to agree again.
CONSENT_VERSION = "voice-v1"
# ~10 s of browser audio is 15 to 160 KB depending on the codec; this leaves room and caps abuse.
MAX_RECORDING_BYTES = 512 * 1024
CREDIT_NAME_MAX = 80
DIALECT_MAX = 40
NOTE_MAX = 280

# Languages whose synthetic drafts reviewers may approve for learners (owner, 2026-11-24): Nandi
# (Kakara's male voice). Kiswahili is native-only: Sauti TTS failed the listening test.
LISTEN_CHECK_LANGS = frozenset({"kln-nandi"})

TargetKind = Literal["item", "lexeme"]
Verdict = Literal["sounds_right", "doesnt_sound_right"]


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
# Safari MP4 (AAC). All of them are transcoded to Ogg Opus before they're stored.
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


# ───────────── what is recorded ─────────────


@dataclass(frozen=True)
class Target:
    """A lesson item or a word, as the recorder and the listen check see it."""

    kind: TargetKind
    id: str
    lang: str
    revision: int
    text: str | None  # exactly what to read (NFC), or None if it needs no audio
    verified: bool

    @property
    def needs_audio(self) -> bool:
        return self.text is not None

    def where(self) -> ColumnElement[bool]:
        """SQL: clips of this target (its own, not a word's fan-out)."""
        if self.kind == "item":
            return AudioAsset.item_id == self.id
        return AudioAsset.lexeme_id == self.id


def item_target(db: Session, item: Item, lang: str | None = None) -> Target:
    return Target(
        kind="item",
        id=item.id,
        lang=lang or item_lang(db, item.id),
        revision=item.revision,
        text=item_audio_text(item),
        verified=item.trust.value == "verified",
    )


def lexeme_target(lexeme: Lexeme) -> Target:
    text = nfc(lexeme.text).strip()
    return Target(
        kind="lexeme",
        id=lexeme.id,
        lang=lexeme.lang,
        revision=lexeme.revision,
        text=text or None,
        verified=lexeme.trust.value == "verified",
    )


def target_of(db: Session, asset: AudioAsset) -> Target | None:
    """The item or word a clip belongs to (None if it's gone)."""
    if asset.item_id is not None:
        item = db.get(Item, asset.item_id)
        return item_target(db, item) if item is not None else None
    if asset.lexeme_id is not None:
        lexeme = db.get(Lexeme, asset.lexeme_id)
        return lexeme_target(lexeme) if lexeme is not None else None
    return None


def pinned_revision(asset: AudioAsset) -> int | None:
    return asset.item_revision if asset.item_id is not None else asset.lexeme_revision


def is_stale(asset: AudioAsset, target: Target) -> bool:
    """A clip recorded (or last confirmed, or voiced) for an earlier revision of its target."""
    pin = pinned_revision(asset)
    return pin is not None and pin != target.revision


def refresh(db: Session, target: Target) -> None:
    """`items.audio_status` after the target's clips changed (a word's clip plays for items that
    say exactly the word)."""
    if target.kind == "item":
        item = db.get(Item, target.id)
        if item is not None:
            refresh_audio_status(db, [item])
    else:
        refresh_word_items(db, target.id)


# ───────────── audit log ─────────────


def log(
    db: Session,
    user_id: uuid.UUID,
    kind: str,
    *,
    asset_id: uuid.UUID | None = None,
    item_id: str | None = None,
    lexeme_id: str | None = None,
) -> None:
    db.add(
        VoiceEvent(
            user_id=user_id, kind=kind, asset_id=asset_id, item_id=item_id, lexeme_id=lexeme_id
        )
    )


def _log_for(db: Session, user_id: uuid.UUID, kind: str, asset: AudioAsset) -> None:
    log(db, user_id, kind, asset_id=asset.id, item_id=asset.item_id, lexeme_id=asset.lexeme_id)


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


def stale_recordings(db: Session, target: Target) -> list[AudioAsset]:
    """The target's reviewer clips recorded for an earlier revision, oldest first."""
    pin = AudioAsset.item_revision if target.kind == "item" else AudioAsset.lexeme_revision
    return list(
        db.scalars(
            select(AudioAsset)
            .where(target.where(), AudioAsset.recorded_by.is_not(None), pin != target.revision)
            .order_by(AudioAsset.created_at, AudioAsset.id)
        )
    )


def confirm_recording(db: Session, asset: AudioAsset, target: Target, by: uuid.UUID) -> bool:
    """Re-pin a stale clip to the target's current revision (the caller checks who may). Logged
    as `recording_confirmed` against the person who confirmed it. False if already current."""
    if not is_stale(asset, target):
        return False
    if target.kind == "item":
        asset.item_revision = target.revision
    else:
        asset.lexeme_revision = target.revision
    db.flush()
    _log_for(db, by, "recording_confirmed", asset)
    refresh(db, target)
    return True


def own_recording(db: Session, user_id: uuid.UUID, target: Target) -> AudioAsset | None:
    return db.scalar(select(AudioAsset).where(AudioAsset.recorded_by == user_id, target.where()))


def save_recording(
    db: Session,
    store: ObjectStore,
    *,
    consent: VoiceConsent,
    target: Target,
    clip: OpusClip,
) -> AudioAsset:
    """Store a reviewer's recording (already transcoded to Opus), replacing their previous one."""
    user_id = consent.user_id
    key = audio_key(target.lang, target.id, "native", clip.sha256, OPUS_EXT)
    previous = db.scalar(
        select(AudioAsset)
        .where(AudioAsset.recorded_by == user_id, target.where())
        .with_for_update()
    )
    if previous is not None and previous.storage_key == key:
        # The same audio again: nothing to store; for a stale clip it reads as a confirmation.
        confirm_recording(db, previous, target, user_id)
        return previous
    store.put(
        key,
        clip.data,
        content_type=OPUS_CONTENT_TYPE,
        cache_control=IMMUTABLE_CACHE_CONTROL,
        metadata={"source": "native"},
    )
    if previous is not None:
        delete_recording(db, store, previous)
    asset = AudioAsset(
        item_id=target.id if target.kind == "item" else None,
        lexeme_id=target.id if target.kind == "lexeme" else None,
        source=AudioSource.native,
        storage_key=key,
        sha256=clip.sha256,
        duration_ms=clip.duration_ms,
        speaker=consent.credit_name if consent.credit else None,
        recorded_by=user_id,
        consent_id=consent.id,
        item_revision=target.revision if target.kind == "item" else None,
        lexeme_revision=target.revision if target.kind == "lexeme" else None,
    )
    db.add(asset)
    db.flush()
    _log_for(db, user_id, "recording_uploaded", asset)
    refresh(db, target)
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
    target = target_of(db, asset)
    user_id = asset.recorded_by
    asset_id, item_id, lexeme_id = asset.id, asset.item_id, asset.lexeme_id
    db.delete(asset)
    db.flush()
    log(db, user_id, "recording_deleted", asset_id=asset_id, item_id=item_id, lexeme_id=lexeme_id)
    if target is not None:
        refresh(db, target)


# ───────────── listen checks (synthetic drafts) ─────────────


def listen_clip(db: Session, target: Target) -> AudioAsset | None:
    """The target's newest current synthetic clip that a listen check is about (pending, approved
    or rejected), in a language whose drafts reviewers may approve; else None."""
    if target.lang not in LISTEN_CHECK_LANGS:
        return None
    pin = AudioAsset.item_revision if target.kind == "item" else AudioAsset.lexeme_revision
    return db.scalar(
        select(AudioAsset)
        .where(
            target.where(),
            AudioAsset.source == AudioSource.synthetic,
            AudioAsset.listen_status.in_(("pending", "approved", "rejected")),
            pin.is_(None) | (pin == target.revision),
        )
        .order_by(AudioAsset.created_at.desc(), AudioAsset.id)
        .limit(1)
    )


def ratings_count(db: Session, asset_id: uuid.UUID) -> tuple[int, int]:
    """(sounds right, doesn't sound right) for one clip."""
    rows = dict(
        db.execute(
            select(AudioRating.verdict, func.count())
            .where(AudioRating.asset_id == asset_id)
            .group_by(AudioRating.verdict)
        ).all()
    )
    return int(rows.get("sounds_right", 0)), int(rows.get("doesnt_sound_right", 0))


def rate_clip(
    db: Session,
    asset: AudioAsset,
    target: Target,
    user_id: uuid.UUID,
    verdict: Verdict,
    note: str | None = None,
) -> AudioAsset:
    """A reviewer's listen check (the caller checks they review the language). One "Sounds right"
    makes a pending draft servable; "Doesn't sound right" rejects a pending or approved clip, so
    the target stays in "Needs audio". A rejected or retired clip can't be rated."""
    if asset.source is not AudioSource.synthetic:
        raise VoiceError(404, "clip_not_found", "No such synthetic clip.")
    if target.lang not in LISTEN_CHECK_LANGS:
        raise VoiceError(
            400,
            "listen_check_unavailable",
            "Synthetic audio isn't used for this language: it needs native recordings.",
        )
    if target.text is None:
        raise VoiceError(400, "audio_not_needed", "This item has no audio any more.")
    if is_stale(asset, target):
        raise VoiceError(
            409, "clip_outdated", "The text changed after this clip was made. It won't be used."
        )
    if asset.listen_status in ("rejected", "retired"):
        raise VoiceError(409, "clip_rejected", "This clip was already taken out.")
    clean_note = _clean(note, NOTE_MAX, "note")
    if verdict == "sounds_right":
        if asset.listen_status == "pending":
            asset.listen_status = "approved"
    else:
        asset.listen_status = "rejected"
    db.add(
        AudioRating(
            asset_id=asset.id,
            user_id=user_id,
            lang=target.lang,
            item_id=target.id if target.kind == "item" else None,
            lexeme_id=target.id if target.kind == "lexeme" else None,
            revision=target.revision,
            text=target.text,
            speaker=asset.speaker,
            verdict=verdict,
            note=clean_note,
        )
    )
    db.flush()
    refresh(db, target)
    return asset
