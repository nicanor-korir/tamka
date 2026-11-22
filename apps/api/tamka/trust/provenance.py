"""Where content came from, in one place (CLAUDE.md rule 2; owner review 2026-11-22).

`origin` is computed from lexeme `sources` (and an item's own provenance) and shown next to the
trust badge, so learners and reviewers can tell hand-written content from AI-assisted drafts:

- person: every lexeme was written by a person (sources `owner` or `contributor`);
- ai_assisted: any lexeme comes from the starter kit (`seed-kit`), drafted with AI assistance;
- ai_generated: produced by the generation pipeline (item provenance source `gen`, or `ai`);
- unknown: no recorded source.
The worst case wins: one AI-assisted lexeme makes the item ai_assisted.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.models import Item, ItemLexeme, Lexeme

Origin = Literal["person", "ai_assisted", "ai_generated", "unknown"]
PERSON_SOURCES = frozenset({"owner", "contributor"})
AI_ASSISTED_SOURCES = frozenset({"seed-kit"})
AI_GENERATED_SOURCES = frozenset({"gen", "ai"})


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
