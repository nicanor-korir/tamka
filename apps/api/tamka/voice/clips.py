"""Which clip learners hear (P2; docs/05-API.md → Audio). One rule for lessons, reviews, the
lexicon and word pages, the landing sample and the reviewer's "Needs audio" queue:

1. **Servable** clips only: native recordings, and synthetic clips a reviewer of the language
   approved in a listen check (`listen_status = 'approved'`). Drafts (`pending`), rejected and
   retired clips are never served (owner decision 2026-11-24).
2. **Current** clips only: a clip pinned to an earlier revision of its item (or word) is hidden
   until the recorder or a lead confirms it (owner decision 2026-11-23).
3. **Native beats synthetic**, always. Among clips of the same kind, the item's own clip beats a
   word's, and the newest wins.
4. **Word fan-out**: an item whose audio says exactly one of its words (NFC, trimmed, case-folded;
   e.g. a choose_meaning prompt "Chamgei" practising the word "Chamgei") may use that word's clip,
   as the offline native uploader does (`tamka_ml.tts.native`). The other way round (a word page
   using an item's clip) is `courses.phrases.clips_for`.
5. **Active recorders only** (M8-03): a recording by an account that is scheduled for deletion or
   deleted is never served (it stays stored under the `retain` final action, unused).
6. **Native recordings only** (M8-03, owner decision 5): for a learner who chose it, synthetic
   clips are left out everywhere. Every function that picks clips takes `native_only` with no
   default, so each caller decides: learner-facing routes pass
   `tamka.account.settings.hears_native_only(db, learner)` (False for visitors); internal ones
   (audio status, coverage, the reviewer desk) pass False.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.orm import Session

from tamka.content.load import needs_audio
from tamka.models import (
    AudioAsset,
    AudioSource,
    ExerciseType,
    Item,
    ItemLexeme,
    Lexeme,
    User,
    audio_is_current,
)
from tamka.text import nfc

KAKARA_SPEAKER = "Kakara (KalenjinAI), synthetic"


def recorder_active() -> ColumnElement[bool]:
    """SQL: not a recording by an account scheduled for deletion or deleted (rule 5)."""
    return or_(
        AudioAsset.recorded_by.is_(None),
        select(User.id)
        .where(
            User.id == AudioAsset.recorded_by,
            User.deletion_requested_at.is_(None),
            User.deleted_at.is_(None),
        )
        .exists(),
    )


def servable() -> ColumnElement[bool]:
    """SQL: learners may hear this clip (if it's also current)."""
    return and_(
        or_(AudioAsset.source == AudioSource.native, AudioAsset.listen_status == "approved"),
        recorder_active(),
    )


def lexeme_clip_is_current() -> ColumnElement[bool]:
    """SQL: the clip isn't pinned to an earlier revision of its word. Needs `lexemes` joined on
    `audio_assets.lexeme_id`."""
    return or_(AudioAsset.lexeme_revision.is_(None), AudioAsset.lexeme_revision == Lexeme.revision)


def same_words(a: str, b: str) -> bool:
    """The fan-out match: same text after NFC, trimming and case-folding."""
    return nfc(a).strip().casefold() == nfc(b).strip().casefold()


def item_needs_audio(item: Item) -> bool:
    return needs_audio({"type": item.type.value, "prompt": item.prompt})


def audio_text(kind: ExerciseType, prompt: dict[str, Any], answer: dict[str, Any]) -> str | None:
    """What an item's audio says (NFC): listen_type → the first accepted answer; anything else
    with `prompt.audio` → the prompt text. Same rule as the TTS batch (tamka_ml.tts.targets)."""
    if not needs_audio({"type": kind.value, "prompt": prompt}):
        return None
    if kind is ExerciseType.listen_type:
        accepted = answer.get("accepted") or []
        text = accepted[0] if accepted else None
    else:
        text = prompt.get("text")
    if not isinstance(text, str) or not nfc(text).strip():
        return None
    return nfc(text).strip()


def item_audio_text(item: Item) -> str | None:
    return audio_text(item.type, item.prompt, item.answer)


def _rank(asset: AudioAsset, own: bool) -> tuple[int, int, float]:
    return (
        0 if asset.source is AudioSource.native else 1,
        0 if own else 1,
        -asset.created_at.timestamp(),
    )


def words_said_by(db: Session, items: Iterable[Item]) -> dict[str, list[Lexeme]]:
    """{item id: its words whose text is exactly what the item's audio says}."""
    said = {i.id: t for i in items if (t := item_audio_text(i)) is not None}
    out: dict[str, list[Lexeme]] = defaultdict(list)
    if not said:
        return out
    rows = db.execute(
        select(ItemLexeme.item_id, Lexeme)
        .join(Lexeme, Lexeme.id == ItemLexeme.lexeme_id)
        .where(ItemLexeme.item_id.in_(list(said)))
        .order_by(ItemLexeme.item_id, Lexeme.id)
    )
    for item_id, lexeme in rows:
        if same_words(said[item_id], lexeme.text):
            out[item_id].append(lexeme)
    return out


def servable_for(native_only: bool) -> ColumnElement[bool]:
    """`servable()`, or only native recordings for a learner who chose "Native recordings only"
    (rule 6)."""
    if native_only:
        return and_(AudioAsset.source == AudioSource.native, recorder_active())
    return servable()


def own_lexeme_clips(
    db: Session, lexeme_ids: Sequence[str], *, native_only: bool
) -> dict[str, list[AudioAsset]]:
    """Servable, current clips recorded for each word itself."""
    out: dict[str, list[AudioAsset]] = defaultdict(list)
    if not lexeme_ids:
        return out
    rows = db.scalars(
        select(AudioAsset)
        .join(Lexeme, Lexeme.id == AudioAsset.lexeme_id)
        .where(
            AudioAsset.lexeme_id.in_(list(lexeme_ids)),
            lexeme_clip_is_current(),
            servable_for(native_only),
        )
    )
    for asset in rows:
        assert asset.lexeme_id is not None
        out[asset.lexeme_id].append(asset)
    return out


def best_audio_by_lexeme(
    db: Session, lexeme_ids: Sequence[str], *, native_only: bool
) -> dict[str, AudioAsset]:
    """Each word's best own clip (no item fallback; see `courses.phrases.clips_for`)."""
    return {
        lid: min(clips, key=lambda a: _rank(a, True))
        for lid, clips in own_lexeme_clips(db, lexeme_ids, native_only=native_only).items()
        if clips
    }


def best_audio_by_item(
    db: Session, item_ids: Sequence[str], *, native_only: bool
) -> dict[str, AudioAsset]:
    """The clip learners hear for each item (module doc). Items without one are left out.
    `native_only`: the learner chose "Native recordings only" (rule 6), so approved synthetic
    clips are left out as well."""
    if not item_ids:
        return {}
    ids = list(dict.fromkeys(item_ids))
    candidates: dict[str, list[tuple[tuple[int, int, float], AudioAsset]]] = defaultdict(list)
    for asset in db.scalars(
        select(AudioAsset)
        .join(Item, Item.id == AudioAsset.item_id)
        .where(AudioAsset.item_id.in_(ids), audio_is_current(), servable_for(native_only))
    ):
        assert asset.item_id is not None
        candidates[asset.item_id].append((_rank(asset, True), asset))
    items = list(db.scalars(select(Item).where(Item.id.in_(ids))))
    words = words_said_by(db, items)
    word_clips = own_lexeme_clips(
        db, sorted({lx.id for lxs in words.values() for lx in lxs}), native_only=native_only
    )
    for item_id, lexemes in words.items():
        for lx in lexemes:
            for asset in word_clips.get(lx.id, []):
                candidates[item_id].append((_rank(asset, False), asset))
    return {i: min(c, key=lambda p: p[0])[1] for i, c in candidates.items() if c}


def refresh_audio_status(db: Session, items: Sequence[Item]) -> int:
    """`items.audio_status` from the servable clips (own or a word's). Returns rows changed."""
    db.flush()
    best = best_audio_by_item(db, [i.id for i in items if item_needs_audio(i)], native_only=False)
    changed = 0
    for item in items:
        if not item_needs_audio(item):
            status = "not_needed"
        else:
            status = "ready" if item.id in best else "missing"
        if item.audio_status != status:
            item.audio_status = status
            changed += 1
    db.flush()
    return changed


def items_using_word(db: Session, lexeme: Lexeme) -> list[Item]:
    """Items linked to the word whose audio says exactly the word (the fan-out targets)."""
    items = db.scalars(
        select(Item)
        .join(ItemLexeme, ItemLexeme.item_id == Item.id)
        .where(ItemLexeme.lexeme_id == lexeme.id)
        .order_by(Item.id)
    )
    return [
        i for i in items if (t := item_audio_text(i)) is not None and same_words(t, lexeme.text)
    ]


def refresh_word_items(db: Session, lexeme_id: str) -> int:
    """After a word's clips changed: the audio status of the items that use its clip."""
    lexeme = db.get(Lexeme, lexeme_id)
    return refresh_audio_status(db, items_using_word(db, lexeme)) if lexeme else 0


def refresh_all(db: Session) -> int:
    """Every item's audio status (after a content load)."""
    return refresh_audio_status(db, list(db.scalars(select(Item))))
