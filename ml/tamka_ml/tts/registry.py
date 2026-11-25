"""Postgres side of the audio pipeline: read targets and assets, write `audio_assets` rows and
`items.audio_status`. Uses the API's SQLAlchemy models (`tamka.models`)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import ColumnElement, delete, select, update
from sqlalchemy.orm import Session

from tamka.models import AudioAsset, AudioSource, Item, Lesson, Lexeme, Unit, audio_is_current
from tamka.text import nfc
from tamka.voice.clips import best_audio_by_item
from tamka_ml.tts.targets import (
    AssetInfo,
    AudioTarget,
    AudioTextError,
    TargetKind,
    item_audio_status,
    item_audio_text,
    needs_audio,
)


@dataclass
class Targets:
    items: list[AudioTarget] = field(default_factory=list)
    lexemes: list[AudioTarget] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def all(self) -> list[AudioTarget]:
        return [*self.items, *self.lexemes]


def load_targets(session: Session, langs: set[str] | None = None) -> Targets:
    out = Targets()
    rows = session.execute(
        select(Item, Unit.lang)
        .join(Lesson, Item.lesson_id == Lesson.id)
        .join(Unit, Lesson.unit_id == Unit.id)
        .order_by(Item.id)
    )
    for item, lang in rows:
        if langs and lang not in langs:
            continue
        needed = needs_audio(item.type.value, item.prompt)
        try:
            text = item_audio_text(item.type.value, item.prompt, item.answer)
        except AudioTextError as exc:
            out.errors.append(f"item {item.id}: {exc}")
            text = None
        out.items.append(
            AudioTarget(
                kind="item",
                id=item.id,
                lang=lang,
                text=text,
                needs_audio=needed,
                trust=item.trust.value,
            )
        )
    for lex in session.scalars(select(Lexeme).order_by(Lexeme.id)):
        if langs and lex.lang not in langs:
            continue
        out.lexemes.append(
            AudioTarget(
                kind="lexeme",
                id=lex.id,
                lang=lex.lang,
                text=nfc(lex.text).strip(),
                trust=lex.trust.value,
            )
        )
    return out


def load_assets(session: Session) -> dict[tuple[TargetKind, str], list[AssetInfo]]:
    out: dict[tuple[TargetKind, str], list[AssetInfo]] = defaultdict(list)
    # A reviewer clip recorded for an earlier revision of its item is ignored (it isn't served
    # until it's confirmed), so the item gets synthetic audio meanwhile.
    rows = session.scalars(
        select(AudioAsset)
        .outerjoin(Item, Item.id == AudioAsset.item_id)
        .where(audio_is_current())
        .order_by(AudioAsset.created_at)
    )
    for a in rows:
        info = AssetInfo(a.source.value, a.storage_key, a.speaker, a.sha256)
        if a.item_id is not None:
            out[("item", a.item_id)].append(info)
        if a.lexeme_id is not None:
            out[("lexeme", a.lexeme_id)].append(info)
    return out


def _target_filter(kind: TargetKind, target_id: str) -> ColumnElement[bool]:
    return AudioAsset.item_id == target_id if kind == "item" else AudioAsset.lexeme_id == target_id


def register_asset(
    session: Session,
    *,
    kind: TargetKind,
    target_id: str,
    source: Literal["native", "synthetic"],
    storage_key: str,
    sha256: str,
    duration_ms: int | None,
    speaker: str | None,
    listen_status: str | None = None,
) -> bool:
    """Record one clip for one target. Returns False if that exact clip was already recorded.

    `listen_status` is required for synthetic clips (P2): learners hear a synthetic clip only once
    a reviewer approved it in a listen check (`tamka.voice.clips`).

    Native beats synthetic: registering a native clip deletes the target's synthetic rows, and a
    synthetic clip is never registered for a target that has a native one (a reviewer clip
    recorded for an earlier revision of its item doesn't count: it isn't served). A new synthetic
    clip replaces the target's older synthetic rows (e.g. after a text change). Objects in the
    bucket are left alone: keys are content-addressed and tiny, and signed URLs already handed out
    stay valid. Several native clips per target may coexist (different speakers).
    """
    if (source == "synthetic") != (listen_status is not None):
        raise ValueError("synthetic clips need a listen_status, native clips none")
    where = _target_filter(kind, target_id)
    rows = list(session.scalars(select(AudioAsset).where(where)))
    if any(r.storage_key == storage_key for r in rows):
        return False
    revision = (
        session.scalar(select(Item.revision).where(Item.id == target_id))
        if kind == "item"
        else None
    )
    live_native = [
        r
        for r in rows
        if r.source == AudioSource.native
        and (r.item_revision is None or r.item_revision == revision)
    ]
    if source == "synthetic" and live_native:
        return False
    if any(r.source == AudioSource.synthetic for r in rows):
        session.execute(delete(AudioAsset).where(where, AudioAsset.source == AudioSource.synthetic))
    session.add(
        AudioAsset(
            item_id=target_id if kind == "item" else None,
            lexeme_id=target_id if kind == "lexeme" else None,
            source=AudioSource(source),
            storage_key=storage_key,
            sha256=sha256,
            duration_ms=duration_ms,
            speaker=speaker,
            listen_status=listen_status,
        )
    )
    session.flush()
    return True


def refresh_audio_status(session: Session, items: list[AudioTarget]) -> dict[str, int]:
    """Set `items.audio_status` from the clips learners may hear (`tamka.voice.clips`: native or
    approved synthetic, current, the item's own or its word's). Only writes rows that change."""
    session.flush()
    needed = [t.id for t in items if t.needs_audio]
    with_audio = set(best_audio_by_item(session, needed, native_only=False))
    current = {i: s for i, s in session.execute(select(Item.id, Item.audio_status))}
    changed = 0
    for t in items:
        status = item_audio_status(t, t.id in with_audio)
        if current.get(t.id) != status:
            session.execute(update(Item).where(Item.id == t.id).values(audio_status=status))
            changed += 1
    session.flush()
    return {"changed": changed}


def missing_by_lang(session: Session, *, verified_only: bool = False) -> dict[str, int]:
    q = (
        select(Unit.lang, Item.id)
        .join(Lesson, Item.lesson_id == Lesson.id)
        .join(Unit, Lesson.unit_id == Unit.id)
        .where(Item.audio_status == "missing")
    )
    if verified_only:
        q = q.where(Item.trust == "verified")
    counts: dict[str, int] = defaultdict(int)
    for lang, _ in session.execute(q):
        counts[lang] += 1
    return dict(counts)
