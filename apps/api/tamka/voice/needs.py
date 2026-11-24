"""The "Needs audio" queue (P2, owner 2026-11-23): verified words and lesson items, in the
reviewer's languages, that learners can't hear in a native voice yet. Nandi first.

- A **word** has native audio when its own native clip is current, or a lesson item that says
  exactly the word has its own native clip (the word page plays that, `courses.phrases`).
- An **item** has native audio when learners get a native clip for it (`voice.clips`: its own,
  or the clip of a word it says exactly). An item that says exactly one of its verified words is
  folded into that word: recording the word covers it, so it isn't listed on its own.
- Each entry carries what learners hear now (an approved synthetic clip, or nothing) and, for
  languages with listen checks (Nandi), the newest synthetic draft and its status.

The Kakara CLI (`tamka_ml.tts.kakara`) uses the same list to decide what to voice.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.courses.phrases import english_text
from tamka.models import (
    AudioAsset,
    AudioSource,
    Item,
    ItemLexeme,
    Language,
    Lesson,
    Lexeme,
    TrustStatus,
    Unit,
)
from tamka.voice.clips import (
    best_audio_by_item,
    best_audio_by_lexeme,
    item_audio_text,
    words_said_by,
)
from tamka.voice.service import LISTEN_CHECK_LANGS, TargetKind

FIRST = "kln-nandi"  # owner: Nandi first (100 verified words, every one with native audio)
STATUS_ORDER = {"core": 0, "beta": 1, "coming_soon": 2}
NO_POSITION = (10**6, 0, 0)


@dataclass
class LanguageAudio:
    lang: str
    name: str
    words: int = 0
    words_native: int = 0
    items: int = 0
    items_native: int = 0
    drafts_to_check: int = 0  # synthetic drafts waiting for a listen check


@dataclass
class NeedsAudio:
    kind: TargetKind
    id: str
    lang: str
    text: str  # what to read
    gloss_en: str | None
    position: tuple[int, int, int]  # (unit, lesson, item) of its first use
    revision: int
    covers: list[str] = field(default_factory=list)  # a word: items that play its clip
    served: AudioAsset | None = None  # what learners hear now (approved synthetic), if anything
    listen: AudioAsset | None = None  # the newest synthetic draft (pending/approved/rejected)


@dataclass
class Overview:
    languages: list[LanguageAudio]
    targets: list[NeedsAudio]


def language_order(db: Session, langs: Sequence[str]) -> list[str]:
    """Nandi first, then course order: core, beta, coming soon, then by code."""
    status = dict(db.execute(select(Language.code, Language.status)).all())
    return sorted(
        set(langs),
        key=lambda c: (c != FIRST, STATUS_ORDER.get(status.get(c, ""), 9), c),
    )


def _drafts(db: Session, kind: TargetKind, revisions: dict[str, int]) -> dict[str, AudioAsset]:
    """The newest current synthetic clip per target with a listen status worth showing."""
    if not revisions:
        return {}
    col = AudioAsset.item_id if kind == "item" else AudioAsset.lexeme_id
    out: dict[str, AudioAsset] = {}
    for asset in db.scalars(
        select(AudioAsset)
        .where(
            col.in_(list(revisions)),
            AudioAsset.source == AudioSource.synthetic,
            AudioAsset.listen_status.in_(("pending", "approved", "rejected")),
        )
        .order_by(AudioAsset.created_at.desc(), AudioAsset.id)
    ):
        target = asset.item_id if kind == "item" else asset.lexeme_id
        pin = asset.item_revision if kind == "item" else asset.lexeme_revision
        assert target is not None
        current = pin is None or pin == revisions[target]
        if current and target not in out:
            out[target] = asset
    return out


def overview(db: Session, langs: Sequence[str]) -> Overview:
    order = language_order(db, langs)
    names = dict(db.execute(select(Language.code, Language.name)).all())
    counts = {lang: LanguageAudio(lang, names.get(lang, lang)) for lang in order}

    lexemes = list(
        db.scalars(
            select(Lexeme)
            .where(Lexeme.lang.in_(order), Lexeme.trust == TrustStatus.verified)
            .order_by(Lexeme.id)
        )
    )
    rows = db.execute(
        select(Item, Unit.lang, Unit.position, Lesson.position)
        .join(Lesson, Lesson.id == Item.lesson_id)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(Unit.lang.in_(order), Item.trust == TrustStatus.verified)
        .order_by(Unit.position, Lesson.position, Item.position, Item.id)
    ).all()
    items = [(i, lang, (u, ln, i.position)) for i, lang, u, ln in rows]
    audible = [(i, lang, pos) for i, lang, pos in items if item_audio_text(i) is not None]

    item_best = best_audio_by_item(db, [i.id for i, _, _ in audible], native_only=False)
    word_best = best_audio_by_lexeme(db, [lx.id for lx in lexemes], native_only=False)
    verified_words = {lx.id: lx for lx in lexemes}
    said = words_said_by(db, [i for i, _, _ in audible])
    covered_by: dict[str, str] = {}  # item → the verified word it says exactly
    covers: dict[str, list[str]] = defaultdict(list)
    for item, _, _ in audible:
        word = next((lx for lx in said.get(item.id, []) if lx.id in verified_words), None)
        if word is not None:
            covered_by[item.id] = word.id
            covers[word.id].append(item.id)

    def native(asset: AudioAsset | None) -> bool:
        return asset is not None and asset.source is AudioSource.native

    def item_own_native(item_id: str) -> bool:
        asset = item_best.get(item_id)
        return native(asset) and asset is not None and asset.item_id == item_id

    # First use of each word in the course (any item that links it, verified or not).
    position: dict[str, tuple[int, int, int]] = {}
    for lexeme_id, u, ln, ip in db.execute(
        select(ItemLexeme.lexeme_id, Unit.position, Lesson.position, Item.position)
        .join(Item, Item.id == ItemLexeme.item_id)
        .join(Lesson, Lesson.id == Item.lesson_id)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(ItemLexeme.lexeme_id.in_(list(verified_words)))
    ):
        here = (u, ln, ip)
        if here < position.get(lexeme_id, NO_POSITION):
            position[lexeme_id] = here

    targets: list[NeedsAudio] = []
    for lx in lexemes:
        c = counts[lx.lang]
        c.words += 1
        has = native(word_best.get(lx.id)) or any(item_own_native(i) for i in covers[lx.id])
        if has:
            c.words_native += 1
            continue
        own = word_best.get(lx.id)
        targets.append(
            NeedsAudio(
                kind="lexeme",
                id=lx.id,
                lang=lx.lang,
                text=lx.text,
                gloss_en=lx.gloss_en,
                position=position.get(lx.id, NO_POSITION),
                revision=lx.revision,
                covers=covers[lx.id],
                served=own,
            )
        )
    for item, lang, pos in audible:
        c = counts[lang]
        c.items += 1
        if native(item_best.get(item.id)):
            c.items_native += 1
            continue
        if item.id in covered_by:
            continue  # recording the word covers it
        text = item_audio_text(item)
        assert text is not None
        targets.append(
            NeedsAudio(
                kind="item",
                id=item.id,
                lang=lang,
                text=text,
                gloss_en=english_text(item.type, item.prompt, item.answer),
                position=pos,
                revision=item.revision,
                served=item_best.get(item.id),
            )
        )

    listen_langs = [lang for lang in order if lang in LISTEN_CHECK_LANGS]
    if listen_langs:
        kinds: tuple[TargetKind, ...] = ("lexeme", "item")
        for kind in kinds:
            mine = {t.id: t.revision for t in targets if t.kind == kind and t.lang in listen_langs}
            drafts = _drafts(db, kind, mine)
            for t in targets:
                if t.kind == kind and t.id in drafts:
                    t.listen = drafts[t.id]
                    if t.listen.listen_status == "pending":
                        counts[t.lang].drafts_to_check += 1

    rank = {lang: n for n, lang in enumerate(order)}
    targets.sort(key=lambda t: (rank[t.lang], t.kind != "lexeme", t.position, t.text, t.id))
    return Overview(languages=list(counts.values()), targets=targets)
