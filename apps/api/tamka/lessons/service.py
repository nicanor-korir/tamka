"""Lesson payloads and attempt grading (M2-01).

The correct answer never leaves the server before an attempt:
- choose_* options are shuffled with a permutation derived from HMAC(secret, item, revision), so
  the authored order (often correct-first) isn't visible and the same payload can be cached
  offline. The client answers with the index it saw; the server maps it back.
- match_pairs tiles get opaque HMAC ids per side, shuffled independently.
- Item lexemes are sent as ids only (their text/gloss would reveal answers); the attempt
  response carries the full lexemes for the feedback sheet.
"""

from __future__ import annotations

import hashlib
import hmac
import random
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.core.settings import Settings
from tamka.grading import Grade, grade_choice, grade_pairs, grade_text
from tamka.models import (
    AudioAsset,
    AudioSource,
    ExerciseType,
    Item,
    ItemLexeme,
    ItemRevision,
    Lesson,
    Lexeme,
    TrustStatus,
    Unit,
)
from tamka.storage import ObjectStore

CHOICE_TYPES = (ExerciseType.choose_meaning, ExerciseType.choose_target)


def servable_trust(settings: Settings) -> tuple[TrustStatus, ...]:
    """CLAUDE.md rule 1: only verified items, unless SERVE_PENDING_CONTENT (dev)."""
    if settings.serve_pending_content:
        return (TrustStatus.verified, TrustStatus.pending_review, TrustStatus.ai_generated)
    return (TrustStatus.verified,)


# ───────────── deterministic, secret-keyed shuffles ─────────────


def _digest(secret: str, *parts: object) -> bytes:
    msg = ":".join(str(p) for p in parts).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).digest()


def permutation(secret: str, item_id: str, revision: int, n: int, salt: str = "opts") -> list[int]:
    """perm[i] = authored index of the option shown at position i."""
    order = list(range(n))
    random.Random(_digest(secret, salt, item_id, revision)).shuffle(order)
    return order


def tile_id(secret: str, item_id: str, revision: int, side: str, index: int) -> str:
    return _digest(secret, "tile", item_id, revision, side, index).hex()[:10]


@dataclass(frozen=True)
class ItemContent:
    """The gradeable content of one revision of an item (current or a snapshot)."""

    id: str
    revision: int
    type: ExerciseType
    prompt: dict[str, Any]
    answer: dict[str, Any]


def present_choices(content: ItemContent, secret: str) -> list[str]:
    options: list[str] = content.answer["options"]
    perm = permutation(secret, content.id, content.revision, len(options))
    return [options[i] for i in perm]


def present_pairs(content: ItemContent, secret: str) -> dict[str, list[dict[str, str]]]:
    pairs: list[list[str]] = content.answer["pairs"]
    left = [
        {"id": tile_id(secret, content.id, content.revision, "a", i), "text": p[0]}
        for i, p in enumerate(pairs)
    ]
    right = [
        {"id": tile_id(secret, content.id, content.revision, "b", i), "text": p[1]}
        for i, p in enumerate(pairs)
    ]
    for side, tiles in (("a", left), ("b", right)):
        perm = permutation(secret, content.id, content.revision, len(tiles), salt=f"tiles-{side}")
        tiles[:] = [tiles[i] for i in perm]
    return {"left": left, "right": right}


# ───────────── loading ─────────────


def lesson_with_lang(db: Session, lesson_id: str) -> tuple[Lesson, str] | None:
    row = db.execute(
        select(Lesson, Unit.lang)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(Lesson.id == lesson_id)
    ).first()
    return (row[0], row[1]) if row else None


def servable_items(db: Session, lesson_id: str, settings: Settings) -> list[Item]:
    return list(
        db.scalars(
            select(Item)
            .where(Item.lesson_id == lesson_id, Item.trust.in_(servable_trust(settings)))
            .order_by(Item.position)
        )
    )


def lexeme_ids_by_item(db: Session, item_ids: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {i: [] for i in item_ids}
    rows = db.execute(
        select(ItemLexeme.item_id, ItemLexeme.lexeme_id)
        .where(ItemLexeme.item_id.in_(item_ids))
        .order_by(ItemLexeme.item_id, ItemLexeme.lexeme_id)
    )
    for item_id, lexeme_id in rows:
        out[item_id].append(lexeme_id)
    return out


def best_audio_by_item(db: Session, item_ids: list[str]) -> dict[str, AudioAsset]:
    """Native recordings first, then the newest synthetic clip."""
    rows = db.scalars(
        select(AudioAsset)
        .where(AudioAsset.item_id.in_(item_ids))
        .order_by(AudioAsset.created_at.desc())
    )
    best: dict[str, AudioAsset] = {}
    for asset in rows:
        assert asset.item_id is not None
        current = best.get(asset.item_id)
        if current is None or (
            current.source is not AudioSource.native and asset.source is AudioSource.native
        ):
            best[asset.item_id] = asset
    return best


def item_dto(
    item: Item,
    lexeme_ids: list[str],
    audio: AudioAsset | None,
    store: ObjectStore,
    secret: str,
) -> dict[str, Any]:
    content = ItemContent(item.id, item.revision, item.type, item.prompt, item.answer)
    dto: dict[str, Any] = {
        "id": item.id,
        "revision": item.revision,
        "type": item.type.value,
        "prompt": dict(item.prompt),
        "trust": item.trust.value,
        "lexemes": [{"id": lx} for lx in lexeme_ids],
        "audio_status": item.audio_status,
    }
    if item.type in CHOICE_TYPES:
        dto["options"] = present_choices(content, secret)
    if item.type is ExerciseType.match_pairs:
        dto["pairs"] = present_pairs(content, secret)
    if audio is not None:
        dto["audio_url"] = store.presigned_get_url(audio.storage_key)
        dto["audio_source"] = audio.source.value
    return dto


# ───────────── grading an attempt ─────────────


class AnswerMismatch(ValueError):
    """The answer's shape doesn't fit the item type."""


def content_at_revision(db: Session, item: Item, revision: int) -> ItemContent | None:
    if revision == item.revision:
        return ItemContent(item.id, item.revision, item.type, item.prompt, item.answer)
    snap = db.get(ItemRevision, (item.id, revision))
    if snap is None:
        return None
    return ItemContent(item.id, snap.revision, snap.type, snap.prompt, snap.answer)


def grade_attempt(
    content: ItemContent, answer: dict[str, Any], secret: str, *, strict_setting: bool
) -> Grade:
    a = content.answer
    if content.type in CHOICE_TYPES:
        if "choice" not in answer:
            raise AnswerMismatch("this item needs {choice}")
        options: list[str] = a["options"]
        shown = int(answer["choice"])
        if not 0 <= shown < len(options):
            raise AnswerMismatch("choice is out of range")
        perm = permutation(secret, content.id, content.revision, len(options))
        return grade_choice(perm[shown], int(a["correct"]), options)
    if content.type is ExerciseType.listen_type:
        if "text" not in answer:
            raise AnswerMismatch("this item needs {text}")
        strict = strict_setting or bool(a.get("strict_diacritics", False))
        return grade_text(str(answer["text"]), list(a["accepted"]), strict=strict)
    if content.type is ExerciseType.match_pairs:
        if "pairs" not in answer:
            raise AnswerMismatch("this item needs {pairs}")
        pairs: list[list[str]] = a["pairs"]
        left = {
            tile_id(secret, content.id, content.revision, "a", i): p[0] for i, p in enumerate(pairs)
        }
        right = {
            tile_id(secret, content.id, content.revision, "b", i): p[1] for i, p in enumerate(pairs)
        }
        try:
            given = [(left[x], right[y]) for x, y in answer["pairs"]]
        except (KeyError, ValueError, TypeError) as exc:
            raise AnswerMismatch("unknown tile id") from exc
        return grade_pairs(given, [(p[0], p[1]) for p in pairs])
    raise AnswerMismatch(f"{content.type.value} items aren't graded by the server")


def lexemes_for(db: Session, item_id: str) -> list[Lexeme]:
    return list(
        db.scalars(
            select(Lexeme)
            .join(ItemLexeme, ItemLexeme.lexeme_id == Lexeme.id)
            .where(ItemLexeme.item_id == item_id)
            .order_by(Lexeme.id)
        )
    )
