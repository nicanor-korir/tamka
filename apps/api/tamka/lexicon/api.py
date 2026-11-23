"""`GET /v1/lexicon` (docs/05-API.md → Lexicon)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, SerializerFunctionWrapHandler, model_serializer
from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.core.db import get_session
from tamka.core.settings import Settings, get_settings
from tamka.lexicon.service import (
    LexiconHit,
    search_lexicon,
    visible_statuses,
    words_per_language,
)
from tamka.models import AudioAsset, AudioSource, TrustStatus
from tamka.storage import ObjectStore, get_object_store
from tamka.trust.provenance import CheckedBy, checked_by, language_names, lexeme_origin

router = APIRouter(prefix="/v1", tags=["lexicon"])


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


def best_audio_by_lexeme(session: Session, lexeme_ids: list[str]) -> dict[str, AudioAsset]:
    """Native recordings first, then the newest synthetic clip (same rule as lesson items)."""
    best: dict[str, AudioAsset] = {}
    for asset in session.scalars(
        select(AudioAsset)
        .where(AudioAsset.lexeme_id.in_(lexeme_ids))
        .order_by(AudioAsset.created_at.desc())
    ):
        assert asset.lexeme_id is not None
        current = best.get(asset.lexeme_id)
        if current is None or (
            current.source is not AudioSource.native and asset.source is AudioSource.native
        ):
            best[asset.lexeme_id] = asset
    return best


def _entry(
    hit: LexiconHit, audio: AudioAsset | None, store: ObjectStore, names: dict[str, str]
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
    )


@router.get(
    "/lexicon",
    response_model=LexiconPage,
    summary="Search the lexicon (accent-insensitive, lemma and English gloss)",
)
def get_lexicon(
    session: Annotated[Session, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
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
    audio = best_audio_by_lexeme(session, [h.lexeme.id for h in result.hits])
    names = language_names(session)
    return LexiconPage(
        items=[_entry(h, audio.get(h.lexeme.id), store, names) for h in result.hits],
        next_cursor=result.next_cursor,
        total=result.total,
        words_by_lang=words_per_language(session, statuses),
    )
