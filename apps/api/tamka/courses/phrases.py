"""Phrases taken from served content (design pass, owner 2026-11-23; docs/05-API.md).

Everything here reads verified (servable) items and lexemes only, so no Kenyan-language text is
ever made up: a lesson's key phrase, a unit's word count, a word's examples, the phrase of the
day and the clip that speaks a phrase all come from content/ through the database.

- **Target text** of an item: what the learner sees or hears in the language being learned
  (choose_meaning / speak_compare: `prompt.text`; choose_target: the correct option; listen_type:
  the first accepted answer; match_pairs: none). Its **English** is the correct option, `text_en`
  or `hint_en`.
- **Clips.** A phrase's clip is its lexeme's own recording if there is one, else the clip of a
  servable item whose target text is exactly that phrase (NFC; same words, same voice). Native
  recordings beat synthetic ones, and only servable, current clips count (`tamka.voice.clips`:
  native, or synthetic approved in a listen check), as everywhere else.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.core.settings import Settings
from tamka.lessons.service import best_audio_by_item, servable_item
from tamka.models import AudioAsset, AudioSource, ExerciseType, Item, ItemLexeme, Lesson, Unit
from tamka.text import fold, nfc
from tamka.voice.clips import best_audio_by_lexeme


def target_text(kind: ExerciseType, prompt: dict[str, Any], answer: dict[str, Any]) -> str | None:
    """The item's text in the language being learned, or None (match_pairs, malformed rows)."""
    try:
        if kind in (ExerciseType.choose_meaning, ExerciseType.speak_compare):
            text = prompt.get("text")
        elif kind is ExerciseType.choose_target:
            text = answer["options"][int(answer["correct"])]
        elif kind is ExerciseType.listen_type:
            text = answer["accepted"][0]
        else:
            return None
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return nfc(text) if isinstance(text, str) and text.strip() else None


def english_text(kind: ExerciseType, prompt: dict[str, Any], answer: dict[str, Any]) -> str | None:
    """The item's English meaning, as the course states it."""
    try:
        if kind is ExerciseType.choose_meaning:
            text = answer["options"][int(answer["correct"])]
        elif kind is ExerciseType.choose_target:
            text = prompt.get("text_en")
        elif kind is ExerciseType.listen_type:
            text = prompt.get("hint_en")
        elif kind is ExerciseType.speak_compare:
            text = prompt.get("text_en")
        else:
            return None
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return text if isinstance(text, str) and text.strip() else None


@dataclass(frozen=True)
class ServedItem:
    """A servable item with what the phrase helpers need, in course order."""

    item: Item
    lang: str
    unit_id: str
    unit_title: str
    lesson_id: str
    lesson_title: str
    lexeme_ids: tuple[str, ...]
    target: str | None
    english: str | None


def served_items(
    db: Session, settings: Settings, langs: Iterable[str], *, unit_id: str | None = None
) -> list[ServedItem]:
    """Servable items of `langs` (CLAUDE.md rule 1, strictly), by unit, lesson and item position."""
    langs = list(set(langs))
    if not langs:
        return []
    stmt = (
        select(Item, Unit.lang, Unit.id, Unit.title, Lesson.id, Lesson.title)
        .join(Lesson, Lesson.id == Item.lesson_id)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(Unit.lang.in_(langs), servable_item(settings))
        .order_by(Unit.lang, Unit.position, Lesson.position, Item.position)
    )
    if unit_id is not None:
        stmt = stmt.where(Unit.id == unit_id)
    rows = db.execute(stmt).all()
    links: dict[str, list[str]] = {}
    ids = [r[0].id for r in rows]
    if ids:
        for item_id, lexeme_id in db.execute(
            select(ItemLexeme.item_id, ItemLexeme.lexeme_id)
            .where(ItemLexeme.item_id.in_(ids))
            .order_by(ItemLexeme.item_id, ItemLexeme.lexeme_id)
        ):
            links.setdefault(item_id, []).append(lexeme_id)
    return [
        ServedItem(
            item=item,
            lang=lang,
            unit_id=uid,
            unit_title=utitle,
            lesson_id=lid,
            lesson_title=ltitle,
            lexeme_ids=tuple(links.get(item.id, [])),
            target=target_text(item.type, item.prompt, item.answer),
            english=english_text(item.type, item.prompt, item.answer),
        )
        for item, lang, uid, utitle, lid, ltitle in rows
    ]


def key_lexeme(items: Sequence[ServedItem]) -> str | None:
    """A lesson's key phrase: the word of its first single-word item (the lesson's first target
    phrase), else the first word of its first item. `items` are one lesson's, in order."""
    for si in items:
        if len(si.lexeme_ids) == 1:
            return si.lexeme_ids[0]
    for si in items:
        if si.lexeme_ids:
            return si.lexeme_ids[0]
    return None


def taught_lexemes(items: Iterable[ServedItem]) -> list[str]:
    """Distinct words the items practise, in course order."""
    seen: dict[str, None] = {}
    for si in items:
        for lx in si.lexeme_ids:
            seen.setdefault(lx, None)
    return list(seen)


def _better(current: AudioAsset | None, candidate: AudioAsset) -> bool:
    if current is None:
        return True
    return current.source is not AudioSource.native and candidate.source is AudioSource.native


def clips_for(
    db: Session, phrases: dict[str, str], items: Sequence[ServedItem], *, native_only: bool
) -> dict[str, AudioAsset]:
    """The best clip per lexeme id in `phrases` ({lexeme id: its text}). The lexeme's own clip,
    else the clip of a servable item whose target text is exactly the phrase (see module doc).
    `native_only`: the learner's "Native recordings only" (tamka.account.settings)."""
    best: dict[str, AudioAsset] = {}
    if not phrases:
        return best
    # Servable, current clips only (tamka.voice.clips): native, or synthetic a reviewer approved.
    best.update(best_audio_by_lexeme(db, list(phrases), native_only=native_only))
    missing = {lid: nfc(text) for lid, text in phrases.items() if lid not in best}
    if not missing:
        return best
    candidates = [si for si in items if si.target is not None]
    item_audio = best_audio_by_item(db, [si.item.id for si in candidates], native_only=native_only)
    for lid, text in missing.items():
        for si in candidates:
            asset = item_audio.get(si.item.id)
            if asset is not None and si.target == text and _better(best.get(lid), asset):
                best[lid] = asset
    return best


@dataclass(frozen=True)
class Example:
    item_id: str
    lesson_id: str
    text: str
    gloss_en: str | None


def _contains_word(haystack: str, needle: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack) is not None


def examples_for(
    words: dict[str, tuple[str, str]], items: Sequence[ServedItem], limit: int
) -> dict[str, list[Example]]:
    """Up to `limit` examples per word ({lexeme id: (lang, text)}): servable items whose target
    text uses the word but isn't just the word (a longer phrase), the items that practise it
    first, then course order; one example per distinct text (accents and case ignored)."""
    out: dict[str, list[Example]] = {}
    for lid, (lang, text) in words.items():
        folded = fold(text)
        linked: list[ServedItem] = []
        other: list[ServedItem] = []
        for si in items:
            if si.lang != lang or si.target is None:
                continue
            ft = fold(si.target)
            if ft == folded:
                continue
            if lid in si.lexeme_ids:
                linked.append(si)
            elif folded and _contains_word(ft, folded):
                other.append(si)
        seen: set[str] = set()
        found: list[Example] = []
        for si in linked + other:
            assert si.target is not None
            key = fold(si.target)
            if key in seen:
                continue
            seen.add(key)
            found.append(Example(si.item.id, si.lesson_id, si.target, si.english))
            if len(found) >= limit:
                break
        out[lid] = found
    return out


def daily_index(lang: str, day: date, n: int) -> int:
    """A stable pick for a calendar day: the same for everyone that date, another the next."""
    digest = hashlib.sha256(f"phrase-of-the-day:{lang}:{day.isoformat()}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % n
