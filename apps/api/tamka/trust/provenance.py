"""Where content came from, in one place (CLAUDE.md rule 2; owner review 2026-11-22).

`origin` is computed from lexeme `sources` (and an item's own provenance) and shown next to the
trust badge, so learners and reviewers can tell hand-written content from AI-assisted drafts:

- person: every lexeme was written by a person (sources `owner` or `contributor`, or a published
  source in `PUBLISHED_SOURCES`, e.g. `hollis1909`, credited on the word page);
- ai_assisted: any lexeme comes from the starter kit (`seed-kit`), drafted with AI assistance;
- ai_generated: produced by the generation pipeline (item provenance source `gen`, or `ai`), or
  a word proposed by the candidate-word queue (P3: lexeme source `ai-candidate`);
- unknown: no recorded source.
The worst case wins: one AI-assisted lexeme makes the item ai_assisted.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.models import Item, ItemLexeme, Language, Lexeme, TrustStatus

Origin = Literal["person", "ai_assisted", "ai_generated", "unknown"]
# Published, human-written sources (each has a row in docs/06 → Licence register) and the credit
# line shown on the page of a word that comes from one.
PUBLISHED_SOURCES: Mapping[str, str] = {
    "hollis1909": "Source: A. C. Hollis, The Nandi (1909)",
    # R-13: corpus sentences recorded in the studio (licence row in docs/06; CC BY 4.0 credit).
    "usiu-kalenjin-kiswahili-v1.0.0": (
        "Source: Kalenjin-Kiswahili Parallel Corpus v1.0.0 by USIU-Africa, Kabarak University "
        "and Maseno University (Lacuna Fund), CC BY 4.0"
    ),
}
PERSON_SOURCES = frozenset({"owner", "contributor", *PUBLISHED_SOURCES})
AI_ASSISTED_SOURCES = frozenset({"seed-kit"})
AI_GENERATED_SOURCES = frozenset({"gen", "ai", "ai-candidate"})


def origin_of(
    sources: Iterable[Iterable[str]], provenance: Mapping[str, Any] | None = None
) -> Origin:
    if provenance and provenance.get("source") in AI_GENERATED_SOURCES:
        return "ai_generated"
    lists = [set(s) for s in sources]
    flat = set().union(*lists) if lists else set()
    if flat & AI_GENERATED_SOURCES:
        return "ai_generated"
    if flat & AI_ASSISTED_SOURCES:
        return "ai_assisted"
    if lists and all(s & PERSON_SOURCES for s in lists):
        return "person"
    return "unknown"


def lexeme_origin(sources: Iterable[str]) -> Origin:
    return origin_of([sources])


def source_credits(sources: Iterable[str]) -> list[str]:
    """Credit lines for the published sources a lexeme comes from, in `sources` order."""
    return [PUBLISHED_SOURCES[s] for s in dict.fromkeys(sources) if s in PUBLISHED_SOURCES]


def item_origins(db: Session, item_ids: list[str]) -> dict[str, Origin]:
    sources: dict[str, list[list[str]]] = {i: [] for i in item_ids}
    for item_id, lexeme_sources in db.execute(
        select(ItemLexeme.item_id, Lexeme.sources)
        .join(Lexeme, Lexeme.id == ItemLexeme.lexeme_id)
        .where(ItemLexeme.item_id.in_(item_ids))
    ):
        sources[item_id].append(list(lexeme_sources))
    provenance: dict[str, dict[str, Any]] = {
        row.id: row.provenance
        for row in db.execute(select(Item.id, Item.provenance).where(Item.id.in_(item_ids)))
    }
    return {i: origin_of(sources[i], provenance.get(i)) for i in item_ids}


class CheckedBy(BaseModel):
    """Who signed the current revision, as counts only (owner review 2026-11-23): "Checked by 2
    reviewers · Kiswahili speaker". No names: reviewers have no way to opt in to being named."""

    count: int  # distinct reviewers who signed the current revision (`reviewed_by`)
    lang: str  # language code of the item or lexeme
    lang_name: str  # its display name ("Kiswahili"), for "<name> speaker"


def checked_by(
    trust: TrustStatus | str, reviewed_by: Iterable[str], lang: str, lang_name: str
) -> CheckedBy | None:
    """Only verified content with at least one recorded signature says who checked it."""
    if TrustStatus(trust) is not TrustStatus.verified:
        return None
    count = len(set(reviewed_by))
    if count == 0:
        return None
    return CheckedBy(count=count, lang=lang, lang_name=lang_name)


def language_names(db: Session) -> dict[str, str]:
    return {code: name for code, name in db.execute(select(Language.code, Language.name))}
