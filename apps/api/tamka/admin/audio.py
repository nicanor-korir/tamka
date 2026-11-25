"""Audio upkeep (P2, A-01): reviewer recordings stored before P2 as the browser made them (WebM,
Ogg or MP4) → Ogg Opus 24 kbps, in place. One code path for `python -m tamka.admin
transcode-clips` and the admin console's "Transcode" button (`POST /v1/admin/audio/transcode`).

Per clip: the Opus object is uploaded, the row is switched to it and committed, and only then is
the old object deleted (unless another row still uses it). Safe to run while the API serves and
from two places at once: each clip is claimed with `FOR UPDATE SKIP LOCKED` while it's converted,
a converted clip no longer matches (its key ends in `.opus`), and ffmpeg runs inside the
transcoder's own one-at-a-time slot (`tamka.voice.transcode`). `limit` bounds one call.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from tamka.models import AudioAsset, Item, Lesson, Lexeme, Unit
from tamka.storage import IMMUTABLE_CACHE_CONTROL, ObjectStore, audio_key
from tamka.voice.service import sniff, target_of
from tamka.voice.transcode import (
    OPUS_CONTENT_TYPE,
    OPUS_EXT,
    TranscodeError,
    Transcoder,
    ffmpeg_transcode,
)

from .schemas import AudioPage, ClipCount, OldClip, StudioImportInfo

Outcome = Literal["transcoded", "would_transcode", "skipped"]
SKIP_WORDS = {"no_target": "no item or word", "object_missing": "object missing or unreadable"}


def not_opus() -> ColumnElement[bool]:
    """SQL: a clip still stored as the browser recorded it."""
    return AudioAsset.storage_key.not_like(f"%.{OPUS_EXT}")


def count_not_opus(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(AudioAsset).where(not_opus())) or 0


@dataclass(frozen=True)
class TranscodeResult:
    asset_id: uuid.UUID
    outcome: Outcome
    old_key: str
    new_key: str | None = None
    old_bytes: int | None = None
    new_bytes: int | None = None
    # Why a clip was skipped: no_target, object_missing, or the transcoder's error code
    # (invalid_audio, recording_too_long, transcoder_busy, transcoder_unavailable).
    reason: str | None = None

    def line(self) -> str:
        """One line of CLI output (the wording `transcode-clips` has printed since P2)."""
        if self.outcome == "skipped":
            why = SKIP_WORDS.get(self.reason or "", self.reason or "skipped")
            return f"skip {self.asset_id} {self.old_key}: {why}"
        what = (
            f"{self.asset_id} {self.old_key} ({self.old_bytes} B) -> "
            f"{self.new_key} ({self.new_bytes} B)"
        )
        verb = "would transcode" if self.outcome == "would_transcode" else "transcoded"
        return f"{verb} {what}"


def transcode_one(
    db: Session, store: ObjectStore, asset: AudioAsset, transcode: Transcoder, *, dry_run: bool
) -> TranscodeResult:
    """Convert one clip (module doc). Commits when it changed the row; changes nothing else."""
    old = asset.storage_key
    target = target_of(db, asset)
    if target is None:
        return TranscodeResult(asset.id, "skipped", old, reason="no_target")
    data = store.get(old)
    container = sniff(data) if data else None
    if data is None or container is None:
        return TranscodeResult(asset.id, "skipped", old, reason="object_missing")
    try:
        clip = transcode(data, container)
    except TranscodeError as exc:
        return TranscodeResult(asset.id, "skipped", old, old_bytes=len(data), reason=exc.code)
    new = audio_key(target.lang, target.id, asset.source.value, clip.sha256, OPUS_EXT)
    done = TranscodeResult(
        asset.id,
        "would_transcode" if dry_run else "transcoded",
        old,
        new_key=new,
        old_bytes=len(data),
        new_bytes=len(clip.data),
    )
    if dry_run:
        return done
    if store.head_metadata(new) is None:
        store.put(
            new,
            clip.data,
            content_type=OPUS_CONTENT_TYPE,
            cache_control=IMMUTABLE_CACHE_CONTROL,
            metadata={"source": asset.source.value},
        )
    asset.storage_key, asset.sha256, asset.duration_ms = new, clip.sha256, clip.duration_ms
    db.commit()  # the row points at the Opus object before the old one goes
    still_used = db.scalar(select(AudioAsset.id).where(AudioAsset.storage_key == old).limit(1))
    if still_used is None:
        store.delete(old)
    return done


def transcode_clips(
    db: Session,
    store: ObjectStore,
    transcode: Transcoder = ffmpeg_transcode,
    *,
    dry_run: bool = False,
    limit: int | None = None,
) -> list[TranscodeResult]:
    """Every clip not stored as Opus (oldest first), or the first `limit` of them."""
    order = (AudioAsset.created_at, AudioAsset.id)
    if dry_run:
        stmt = select(AudioAsset).where(not_opus()).order_by(*order)
        rows = db.scalars(stmt if limit is None else stmt.limit(limit)).all()
        return [transcode_one(db, store, a, transcode, dry_run=True) for a in rows]
    out: list[TranscodeResult] = []
    passed: list[uuid.UUID] = []  # skipped in this call: don't pick them again
    while limit is None or len(out) < limit:
        stmt = select(AudioAsset).where(not_opus())
        if passed:
            stmt = stmt.where(AudioAsset.id.not_in(passed))
        asset = db.scalars(stmt.order_by(*order).limit(1).with_for_update(skip_locked=True)).first()
        if asset is None:
            break
        result = transcode_one(db, store, asset, transcode, dry_run=False)
        if result.outcome == "skipped":
            passed.append(asset.id)
            db.rollback()  # nothing changed; let go of the row
        out.append(result)
    return out


# ───────────── the console's audio page ─────────────

LISTED = 50  # old-format clips listed on the page
TRANSCODE_MAX = 20  # the most one console request converts (schemas.TranscodeIn.limit)


def studio_info(db: Session, admin_id: uuid.UUID) -> StudioImportInfo:
    """The "Import studio recordings" panel (R-11)."""
    from tamka.admin import studio
    from tamka.voice.service import current_consent

    consent = current_consent(db, admin_id)
    return StudioImportInfo(
        consent=consent is not None,
        credit_name=consent.credit_name if consent is not None and consent.credit else None,
        imported=studio.imported_count(db),
        max_mb=studio.MAX_ZIP_BYTES // (1024 * 1024),
        max_clips=studio.MAX_CLIPS,
    )


def audio_page(db: Session, admin_id: uuid.UUID) -> AudioPage:
    """Clips by source and listen status, the oldest clips not stored as Opus yet, and whether
    this admin may import studio recordings."""
    counts = [
        ClipCount(source=source.value, listen_status=status, clips=n)
        for source, status, n in db.execute(
            select(AudioAsset.source, AudioAsset.listen_status, func.count())
            .group_by(AudioAsset.source, AudioAsset.listen_status)
            .order_by(AudioAsset.source, AudioAsset.listen_status.nulls_first())
        )
    ]
    total = sum(c.clips for c in counts)
    old = count_not_opus(db)
    lang = func.coalesce(Unit.lang, Lexeme.lang)
    rows = db.execute(
        select(AudioAsset, lang)
        .outerjoin(Item, Item.id == AudioAsset.item_id)
        .outerjoin(Lesson, Lesson.id == Item.lesson_id)
        .outerjoin(Unit, Unit.id == Lesson.unit_id)
        .outerjoin(Lexeme, Lexeme.id == AudioAsset.lexeme_id)
        .where(not_opus())
        .order_by(AudioAsset.created_at, AudioAsset.id)
        .limit(LISTED)
    ).all()
    return AudioPage(
        by_source=counts,
        total=total,
        opus=total - old,
        not_opus=old,
        old_clips=[
            OldClip(
                id=a.id,
                source=a.source.value,
                lang=code,
                target_kind="item" if a.item_id is not None else "lexeme",
                target_id=a.item_id or a.lexeme_id or "",
                format=a.storage_key.rsplit(".", 1)[-1] if "." in a.storage_key else "",
                created_at=a.created_at,
            )
            for a, code in rows
        ],
        listed=LISTED,
        transcode_max=TRANSCODE_MAX,
        studio=studio_info(db, admin_id),
    )
