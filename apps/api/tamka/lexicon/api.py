"""`GET /v1/lexicon` (docs/05-API.md → Lexicon)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, SerializerFunctionWrapHandler, model_serializer
from sqlalchemy.orm import Session

from tamka.core.db import get_session
from tamka.core.settings import Settings, get_settings
from tamka.lexicon.service import LexiconHit, search_lexicon, visible_statuses
from tamka.models import TrustStatus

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
    audio_url: str | None = Field(default=None, description="Signed URL; omitted until M2-01")
    tags: list[str]

    @model_serializer(mode="wrap")
    def _omit_missing_audio(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        data: dict[str, object] = handler(self)
        if data.get("audio_url") is None:
            data.pop("audio_url", None)
        return data


class LexiconPage(BaseModel):
    items: list[LexiconEntry]
    next_cursor: str | None


def _tags(*values: str | None) -> list[str]:
    """Derived from dialect, register and part of speech, in that order, deduplicated."""
    return list(dict.fromkeys(v for v in values if v))


def _entry(hit: LexiconHit) -> LexiconEntry:
    lx = hit.lexeme
    return LexiconEntry(
        id=lx.id,
        lang=lx.lang,
        text=lx.text,
        gloss_en=lx.gloss_en,
        dialect=lx.dialect,
        register_=lx.register,
        trust=lx.trust,
        audio_url=hit.audio_url,
        tags=_tags(lx.dialect, lx.register, lx.pos),
    )


@router.get(
    "/lexicon",
    response_model=LexiconPage,
    summary="Search the lexicon (accent-insensitive, lemma and English gloss)",
)
def get_lexicon(
    session: Annotated[Session, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    lang: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    verified: bool = True,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> LexiconPage:
    result = search_lexicon(
        session,
        lang=lang,
        q=q,
        statuses=visible_statuses(
            verified=verified, serve_pending_content=settings.serve_pending_content
        ),
        limit=limit,
        cursor=cursor,
    )
    return LexiconPage(items=[_entry(h) for h in result.hits], next_cursor=result.next_cursor)
