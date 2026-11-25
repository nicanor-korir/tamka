"""`GET /v1/lexicon` and `GET /v1/lexicon/{id}` (docs/05-API.md → Lexicon)."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, SerializerFunctionWrapHandler, model_serializer
from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.account.settings import hears_native_only
from tamka.auth.session import Learner, optional_learner
from tamka.core.db import get_session
from tamka.core.errors import ApiError
from tamka.core.settings import Settings, get_settings
from tamka.courses.phrases import Example, ServedItem, clips_for, examples_for, served_items
from tamka.lexicon.service import (
    LexiconHit,
    search_lexicon,
    visible_statuses,
    words_per_language,
)
from tamka.models import AudioAsset, Card, Lexeme, TrustStatus
from tamka.reviews.api import Phase, Strength, phase_of, strength_of
from tamka.srs.cards import to_fsrs
from tamka.srs.scheduler import get_scheduler
from tamka.storage import ObjectStore, get_object_store
from tamka.trust.provenance import (
    CheckedBy,
    checked_by,
    language_names,
    lexeme_origin,
    source_credits,
)

router = APIRouter(prefix="/v1", tags=["lexicon"])
MaybeLearner = Annotated[Learner | None, Depends(optional_learner)]


class ExampleOut(BaseModel):
    """A verified lesson item that uses the word in a longer phrase (tamka.courses.phrases)."""

    item_id: str
    lesson_id: str
    text: str  # target-language text, NFC
    gloss_en: str | None  # its English, as the course states it


def _example(e: Example) -> ExampleOut:
    return ExampleOut(item_id=e.item_id, lesson_id=e.lesson_id, text=e.text, gloss_en=e.gloss_en)


class LexiconEntry(BaseModel):
    id: str
    lang: str
    text: str
    gloss_en: str
    dialect: str | None
    # `register` shadows a BaseModel attribute, so the field is renamed and aliased on output.
    register_: str = Field(serialization_alias="register")
    trust: TrustStatus
    audio_url: str | None = Field(default=None, description="Signed URL (1 h), native first")
    audio_source: Literal["native", "synthetic"] | None = None
    origin: Literal["person", "ai_assisted", "ai_generated", "unknown"]  # tamka.trust.provenance
    pos: str | None = Field(description="Part of speech, shown on request (not a tag)")
    tags: list[str]
    checked_by: CheckedBy | None = None  # verified words only (tamka.trust.provenance)
    example: ExampleOut | None = None  # one verified item using the word, if any (design pass)

    @model_serializer(mode="wrap")
    def _omit_missing_audio(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        data: dict[str, object] = handler(self)
        for key in ("audio_url", "audio_source"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


class LexiconPage(BaseModel):
    items: list[LexiconEntry]
    next_cursor: str | None
    total: int = Field(description="Every word matching q, lang and verified, across all pages")
    words_by_lang: dict[str, int] = Field(
        description="Visible words per language (ignores q and lang); 0 = no lexicon yet"
    )


# Values that say nothing on a card: the default dialect and register (owner review 2026-11-23).
DEFAULT_TAGS = frozenset({"standard", "neutral"})


def _tags(*values: str | None) -> list[str]:
    """Derived from dialect and register, in that order, deduplicated, defaults left out."""
    return list(dict.fromkeys(v for v in values if v and v not in DEFAULT_TAGS))


def _entry(
    hit: LexiconHit,
    audio: AudioAsset | None,
    store: ObjectStore,
    names: dict[str, str],
    example: Example | None = None,
) -> LexiconEntry:
    lx = hit.lexeme
    return LexiconEntry(
        id=lx.id,
        lang=lx.lang,
        text=lx.text,
        gloss_en=lx.gloss_en,
        dialect=lx.dialect,
        register_=lx.register,
        trust=lx.trust,
        audio_url=store.presigned_get_url(audio.storage_key) if audio else hit.audio_url,
        audio_source=audio.source.value if audio else None,
        origin=lexeme_origin(lx.sources),
        pos=lx.pos,
        tags=_tags(lx.dialect, lx.register),
        checked_by=checked_by(lx.trust, lx.reviewed_by, lx.lang, names.get(lx.lang, lx.lang)),
        example=_example(example) if example else None,
    )


def _clips_and_examples(
    session: Session,
    settings: Settings,
    learner: Learner | None,
    lexemes: list[Lexeme],
    limit: int,
) -> tuple[dict[str, AudioAsset], dict[str, list[Example]], list[ServedItem]]:
    """Each word's clip (its own, else a served item that says exactly it; native only if the
    learner chose that, M8-03) and its examples."""
    items = served_items(session, settings, {lx.lang for lx in lexemes})
    clips = clips_for(
        session,
        {lx.id: lx.text for lx in lexemes},
        items,
        native_only=hears_native_only(session, learner),
    )
    examples = examples_for({lx.id: (lx.lang, lx.text) for lx in lexemes}, items, limit)
    return clips, examples, items


@router.get(
    "/lexicon",
    response_model=LexiconPage,
    summary="Search the lexicon (accent-insensitive, lemma and English gloss)",
)
def get_lexicon(
    session: Annotated[Session, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
    learner: MaybeLearner,
    lang: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    verified: bool = True,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> LexiconPage:
    statuses = visible_statuses(
        verified=verified, serve_pending_content=settings.serve_pending_content
    )
    result = search_lexicon(session, lang=lang, q=q, statuses=statuses, limit=limit, cursor=cursor)
    audio, examples, _ = _clips_and_examples(
        session, settings, learner, [h.lexeme for h in result.hits], limit=1
    )
    names = language_names(session)
    return LexiconPage(
        items=[
            _entry(h, audio.get(h.lexeme.id), store, names, next(iter(examples[h.lexeme.id]), None))
            for h in result.hits
        ],
        next_cursor=result.next_cursor,
        total=result.total,
        words_by_lang=words_per_language(session, statuses),
    )


# ───────────── one word (design pass: the word page) ─────────────


class WordLesson(BaseModel):
    id: str
    title: str
    unit_id: str
    unit_title: str


class WordMemoryOut(BaseModel):
    """The learner's FSRS card for this word (docs/04 → Derived values for `strength`)."""

    strength: Strength
    retrievability: float
    state: Phase
    due: datetime


class WordDetail(BaseModel):
    word: LexiconEntry
    examples: list[ExampleOut]  # up to 5 verified items using the word in a longer phrase
    lessons: list[WordLesson]  # lessons whose servable items practise it, in course order
    report_item_id: str | None  # the item a "Report a problem" on this word attaches to
    memory: WordMemoryOut | None  # with a session and a card for the word, else null
    # Credit lines for the published sources the word comes from (docs/06 → Licence register),
    # e.g. "Source: A. C. Hollis, The Nandi (1909)"; [] when there are none.
    credits: list[str] = Field(default_factory=list)


@router.get("/lexicon/{lexeme_id}", response_model=WordDetail, summary="One word, for its page")
def get_word(
    lexeme_id: str,
    session: Annotated[Session, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
    learner: MaybeLearner,
    verified: bool = True,
) -> WordDetail:
    """The word page: the entry (as in the list), its examples, the lessons that teach it, the
    item reports attach to and, with a session, the learner's memory of it. Same visibility as
    the list (verified only unless `verified=false` with SERVE_PENDING_CONTENT). `404
    lexeme_not_found` otherwise."""
    statuses = visible_statuses(
        verified=verified, serve_pending_content=settings.serve_pending_content
    )
    lx = session.get(Lexeme, lexeme_id)
    if lx is None or lx.trust not in statuses:
        raise ApiError(404, "lexeme_not_found", f"Word {lexeme_id} does not exist")
    clips, examples, items = _clips_and_examples(session, settings, learner, [lx], limit=5)
    names = language_names(session)
    found = examples.get(lx.id, [])
    entry = _entry(
        LexiconHit(lexeme=lx, audio_url=None),
        clips.get(lx.id),
        store,
        names,
        found[0] if found else None,
    )
    teaching = [si for si in items if lx.id in si.lexeme_ids]
    lessons: dict[str, WordLesson] = {}
    for si in teaching:
        lessons.setdefault(
            si.lesson_id,
            WordLesson(
                id=si.lesson_id, title=si.lesson_title, unit_id=si.unit_id, unit_title=si.unit_title
            ),
        )
    # Reports attach to an item (POST /reports): the first one practising only this word.
    report = next((si for si in teaching if si.lexeme_ids == (lx.id,)), None) or next(
        iter(teaching), None
    )
    return WordDetail(
        word=entry,
        examples=[_example(e) for e in found],
        lessons=list(lessons.values()),
        report_item_id=report.item.id if report else None,
        memory=_memory(session, settings, learner, lx.id) if learner else None,
        credits=source_credits(lx.sources),
    )


def _memory(
    session: Session, settings: Settings, learner: Learner, lexeme_id: str
) -> WordMemoryOut | None:
    owner = Card.user_id if learner.kind == "user" else Card.guest_id
    card = session.scalar(select(Card).where(owner == learner.id, Card.lexeme_id == lexeme_id))
    if card is None:
        return None
    fsrs_card = to_fsrs(card)
    r = (
        float(get_scheduler(settings).get_card_retrievability(fsrs_card, datetime.now(UTC)))
        if fsrs_card.last_review is not None
        else 0.0
    )
    return WordMemoryOut(
        strength=strength_of(r), retrievability=round(r, 4), state=phase_of(card), due=card.due
    )
