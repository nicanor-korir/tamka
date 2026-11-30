"""Word review (R-10): the word queue by topic and source, a page at a time.

`GET /v1/reviewer/queue?kind=lexeme&topic=&source=&sort=&offset=` (docs/05 → Trust loop). The
decisions themselves go through the usual endpoint, one task at a time, with the usual rules
(tamka.trust.lexemes): there is no "approve all" for words. (Lesson items have one batch path, the
lead-only lesson sign-off, R-14, tamka.trust.signoff: one lesson at a time, every item shown, and
still one decision per item; it never decides a word.)

- **topic**: `tamka.content.meta.topic_of` (the topics file, else an AI candidate's batch topic);
  `none` = no topic.
- **source**: one per word, the first that applies: `ai-candidate`, `hollis1909`, `suggested`
  (a reviewer suggested it in the app), `owner`, `seed-kit`, else `other`.
- **sort**: `priority` (the desk's order: priority, then oldest), `topic` (language, then the
  unit order of topics, then A to Z by the word, accents ignored) or `oldest`.

The word queue is small (hundreds of open word tasks per language), so it's read in one query,
then filtered, counted and sorted here: the topic lives in content/, not in the database. Only
the page is summarised, in a fixed number of queries.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, get_args

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from tamka.content.meta import SourceForms, source_forms, topic_of, topic_rank, word_topics
from tamka.models import (
    LEXEME_TASK_KINDS,
    DecisionKind,
    ItemLexeme,
    Lexeme,
    ReviewDecision,
    ReviewerLanguage,
    ReviewTask,
)
from tamka.text import fold
from tamka.trust.lexemes import lexeme_needs_lead, required_lexeme_approvals
from tamka.trust.service import LEAD_WEIGHT
from tamka.voice.clips import best_audio_by_lexeme

WordSource = Literal["ai-candidate", "hollis1909", "suggested", "owner", "seed-kit", "other"]
WORD_SOURCES: tuple[WordSource, ...] = get_args(WordSource)
WordSort = Literal["priority", "topic", "oldest"]
NO_TOPIC = "none"  # the `topic` filter value for words without one


def word_source(sources: Iterable[str], suggested_by: uuid.UUID | None) -> WordSource:
    """Where the word came from, as the word review groups it."""
    s = set(sources)
    if "ai-candidate" in s:
        return "ai-candidate"
    if "hollis1909" in s:
        return "hollis1909"
    if suggested_by is not None or "contributor" in s:
        return "suggested"
    if "owner" in s:
        return "owner"
    if "seed-kit" in s:
        return "seed-kit"
    return "other"


@dataclass(frozen=True)
class WordRow:
    """One open word task, with what the word review filters and sorts by."""

    task_id: uuid.UUID
    priority: int
    created_at: datetime
    lang: str
    lexeme_id: str
    text: str
    topic: str | None
    source: WordSource


@dataclass(frozen=True)
class Facet:
    value: str
    count: int


@dataclass(frozen=True)
class WordPage:
    task_ids: list[uuid.UUID]  # this page, in order
    total: int  # every task matching the filters
    topics: list[Facet]  # counts per topic, under the source filter
    sources: list[Facet]  # counts per source, under the topic filter


def word_rows(db: Session, where: Sequence[ColumnElement[bool]], root: Path) -> list[WordRow]:
    """Every open word task matching `where` (the queue's own filters)."""
    rows = db.execute(
        select(
            ReviewTask.id,
            ReviewTask.priority,
            ReviewTask.created_at,
            ReviewTask.lang,
            Lexeme.id,
            Lexeme.text,
            Lexeme.sources,
            Lexeme.suggested_by,
            Lexeme.provenance,
        )
        .join(Lexeme, Lexeme.id == ReviewTask.lexeme_id)
        .where(*where, ReviewTask.kind.in_(LEXEME_TASK_KINDS))
    ).all()
    topics: dict[str, Mapping[str, str | None]] = {}
    out: list[WordRow] = []
    for task_id, priority, created, lang, lid, text, sources, suggested_by, prov in rows:
        if lang not in topics:
            topics[lang] = word_topics(root, lang)
        out.append(
            WordRow(
                task_id=task_id,
                priority=priority,
                created_at=created,
                lang=lang,
                lexeme_id=lid,
                text=text,
                topic=topic_of(lid, prov, topics[lang]),
                source=word_source(sources, suggested_by),
            )
        )
    return out


def _topic_matches(row: WordRow, topic: str | None) -> bool:
    return topic is None or (row.topic or NO_TOPIC) == topic


def _source_matches(row: WordRow, source: WordSource | None) -> bool:
    return source is None or row.source == source


def _sort_key(sort: WordSort) -> Any:
    if sort == "topic":
        return lambda r: (r.lang, topic_rank(r.topic), fold(r.text), r.text, r.lexeme_id)
    if sort == "oldest":
        return lambda r: (r.created_at, str(r.task_id))
    return lambda r: (-r.priority, r.created_at, str(r.task_id))


def word_page(
    rows: Sequence[WordRow],
    *,
    topic: str | None,
    source: WordSource | None,
    sort: WordSort,
    offset: int,
    limit: int,
) -> WordPage:
    """Filter, count and sort the word queue; return one page of task ids."""
    # Each facet counts under the other filter ("Food (30)" among the Hollis words, say).
    by_topic = Counter((r.topic or NO_TOPIC) for r in rows if _source_matches(r, source))
    by_source = Counter(r.source for r in rows if _topic_matches(r, topic))
    chosen = sorted(
        (r for r in rows if _topic_matches(r, topic) and _source_matches(r, source)),
        key=_sort_key(sort),
    )
    topics = sorted(
        by_topic.items(), key=lambda kv: topic_rank(None if kv[0] == NO_TOPIC else kv[0])
    )
    return WordPage(
        task_ids=[r.task_id for r in chosen[offset : offset + limit]],
        total=len(chosen),
        topics=[Facet(t, n) for t, n in topics],
        sources=[Facet(s, by_source[s]) for s in WORD_SOURCES if by_source[s]],
    )


# ───────────── the page's words, in a fixed number of queries ─────────────


@dataclass(frozen=True)
class WordFacts:
    """What the word review card shows about one word task (besides the task summary)."""

    lexeme: Lexeme
    approvals: int
    approvals_needed: int
    topic: str | None
    source: WordSource
    forms: SourceForms
    used_by: int
    needs_lead: bool
    audio_key: str | None
    audio_source: str | None


def word_facts(db: Session, root: Path, tasks: Sequence[ReviewTask]) -> dict[uuid.UUID, WordFacts]:
    """Facts for every word task in `tasks` (others are left out)."""
    words = [t for t in tasks if t.item_id is None and t.lexeme_id is not None]
    if not words:
        return {}
    ids = sorted({t.lexeme_id for t in words if t.lexeme_id})
    lexemes = {lx.id: lx for lx in db.scalars(select(Lexeme).where(Lexeme.id.in_(ids)))}
    langs = sorted({t.lang for t in words})
    leads: dict[str, set[uuid.UUID]] = {lang: set() for lang in langs}
    for lang, user_id in db.execute(
        select(ReviewerLanguage.lang, ReviewerLanguage.user_id).where(
            ReviewerLanguage.lang.in_(langs), ReviewerLanguage.is_lead.is_(True)
        )
    ):
        leads[lang].add(user_id)
    approvals: Counter[uuid.UUID] = Counter()
    task_lang = {t.id: t for t in words}
    for task_id, reviewer_id, revision in db.execute(
        select(
            ReviewDecision.task_id, ReviewDecision.reviewer_id, ReviewDecision.item_revision
        ).where(
            ReviewDecision.task_id.in_(list(task_lang)),
            ReviewDecision.decision == DecisionKind.approve,
        )
    ):
        task = task_lang[task_id]
        lexeme = lexemes.get(task.lexeme_id or "")
        if lexeme is not None and revision == lexeme.revision:
            approvals[task_id] += LEAD_WEIGHT if reviewer_id in leads[task.lang] else 1
    # Not dict(result): a Result has .keys() (its columns), so dict() would treat it as a mapping.
    used: dict[str, int] = {
        lexeme_id: int(n)
        for lexeme_id, n in db.execute(
            select(ItemLexeme.lexeme_id, func.count())
            .where(ItemLexeme.lexeme_id.in_(ids))
            .group_by(ItemLexeme.lexeme_id)
        )
    }
    audio = best_audio_by_lexeme(db, ids, native_only=False)  # reviewers hear every servable clip
    topics = {lang: word_topics(root, lang) for lang in langs}
    forms = {lang: source_forms(root, lang) for lang in langs}
    out: dict[uuid.UUID, WordFacts] = {}
    for task in words:
        lexeme = lexemes.get(task.lexeme_id or "")
        if lexeme is None:
            continue
        clip = audio.get(lexeme.id)
        out[task.id] = WordFacts(
            lexeme=lexeme,
            approvals=approvals[task.id],
            approvals_needed=required_lexeme_approvals(lexeme),
            topic=topic_of(lexeme.id, lexeme.provenance, topics[task.lang]),
            source=word_source(lexeme.sources, lexeme.suggested_by),
            forms=forms[task.lang].get(lexeme.id, SourceForms()),
            used_by=int(used.get(lexeme.id, 0)),
            needs_lead=lexeme_needs_lead(lexeme),
            audio_key=clip.storage_key if clip else None,
            audio_source=clip.source.value if clip else None,
        )
    return out
