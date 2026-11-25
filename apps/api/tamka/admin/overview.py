"""Content health per language and what's deployed (A-01; docs/05-API.md → Admin).

A fixed number of grouped queries, whatever the size of the course (no query per language, item or
word). Audio coverage uses the same rule as lessons (`tamka.voice.clips`: native > approved
synthetic > none; a word's clip covers an item that says exactly the word).
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tamka import __version__
from tamka.core.settings import Settings
from tamka.evals.api import reviewer_counts
from tamka.models import (
    AudioSource,
    DecisionKind,
    EvalRun,
    Item,
    Language,
    Lesson,
    Lexeme,
    ReviewDecision,
    ReviewerInterest,
    ReviewTask,
    TrustStatus,
    Unit,
    WordProbeRun,
)
from tamka.voice.clips import best_audio_by_item, item_audio_text

from . import ops
from .schemas import (
    AudioCoverage,
    EvalRunRef,
    LanguageHealth,
    OpenTasks,
    Overview,
    ProbeRunRef,
    ReviewerTotals,
    Status,
    TrustCounts,
)

WINDOW = timedelta(days=7)
STATUS_ORDER = {"core": 0, "beta": 1, "coming_soon": 2}
CANDIDATE_SOURCE = "ai-candidate"  # P3: words proposed by `python -m tamka_ml.candidates`
_SHA = re.compile(r"^[0-9a-f]{7,40}$")


def _trust(rows: list[tuple[str, TrustStatus, int]]) -> dict[str, TrustCounts]:
    out: dict[str, TrustCounts] = {}
    for lang, trust, n in rows:
        setattr(out.setdefault(lang, TrustCounts()), trust.value, n)
    return out


def _audio(db: Session) -> dict[str, AudioCoverage]:
    rows = db.execute(
        select(Item, Unit.lang)
        .join(Lesson, Lesson.id == Item.lesson_id)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(Item.trust == TrustStatus.verified)
    ).all()
    audible = [(item, lang) for item, lang in rows if item_audio_text(item) is not None]
    best = best_audio_by_item(db, [item.id for item, _ in audible], native_only=False)
    out: dict[str, AudioCoverage] = {}
    for item, lang in audible:
        c = out.setdefault(lang, AudioCoverage())
        c.needs_audio += 1
        clip = best.get(item.id)
        if clip is None:
            c.none += 1
        elif clip.source is AudioSource.native:
            c.native += 1
        else:
            c.synthetic += 1
    return out


def overview(db: Session, now: datetime | None = None) -> Overview:
    now = now or datetime.now(UTC)
    languages = sorted(
        db.scalars(select(Language)), key=lambda row: (STATUS_ORDER.get(row.status, 9), row.name)
    )
    lexemes = _trust(
        [
            (lang, trust, n)
            for lang, trust, n in db.execute(
                select(Lexeme.lang, Lexeme.trust, func.count()).group_by(Lexeme.lang, Lexeme.trust)
            )
        ]
    )
    items = _trust(
        [
            (lang, trust, n)
            for lang, trust, n in db.execute(
                select(Unit.lang, Item.trust, func.count())
                .join(Lesson, Lesson.id == Item.lesson_id)
                .join(Unit, Unit.id == Lesson.unit_id)
                .group_by(Unit.lang, Item.trust)
            )
        ]
    )
    tasks: dict[str, OpenTasks] = {}
    for lang, is_word, n in db.execute(
        select(ReviewTask.lang, ReviewTask.lexeme_id.is_not(None), func.count())
        .where(ReviewTask.status == "open")
        .group_by(ReviewTask.lang, ReviewTask.lexeme_id.is_not(None))
    ):
        t = tasks.setdefault(lang, OpenTasks())
        if is_word:
            t.words += n
        else:
            t.items += n
    candidates: dict[str, int] = dict(
        db.execute(
            select(Lexeme.lang, func.count())
            .where(
                Lexeme.trust == TrustStatus.pending_review,
                Lexeme.sources.any(CANDIDATE_SOURCE),  # type: ignore[arg-type]
            )
            .group_by(Lexeme.lang)
        ).all()
    )
    decisions: dict[str, int] = dict(
        db.execute(
            select(ReviewTask.lang, func.count(ReviewDecision.id))
            .join(ReviewTask, ReviewTask.id == ReviewDecision.task_id)
            .where(
                ReviewDecision.created_at >= now - WINDOW,
                ReviewDecision.decision != DecisionKind.skip,
            )
            .group_by(ReviewTask.lang)
        ).all()
    )
    waiting = Counter(db.scalars(select(ReviewerInterest.lang)))
    reviewers = {
        r.lang: ReviewerTotals(leads=r.lead, regular=r.regular) for r in reviewer_counts(db)
    }
    audio = _audio(db)
    return Overview(
        languages=[
            LanguageHealth(
                code=row.code,
                name=row.name,
                status=row.status,
                lexemes=lexemes.get(row.code, TrustCounts()),
                items=items.get(row.code, TrustCounts()),
                open_tasks=tasks.get(row.code, OpenTasks()),
                pending_candidates=candidates.get(row.code, 0),
                audio=audio.get(row.code, AudioCoverage()),
                reviewers=reviewers.get(row.code, ReviewerTotals()),
                decisions_7d=decisions.get(row.code, 0),
                applications=waiting[row.code],
            )
            for row in languages
        ],
        window_days=WINDOW.days,
        generated_at=now,
    )


def _migration(db: Session) -> str | None:
    try:
        with db.begin_nested():
            head = db.scalar(text("SELECT version_num FROM alembic_version LIMIT 1"))
    except SQLAlchemyError:
        return None
    return str(head) if head is not None else None


def status(db: Session, settings: Settings, now: datetime | None = None) -> Status:
    now = now or datetime.now(UTC)
    tag = settings.tag.strip().lower()
    run = db.scalars(select(EvalRun).order_by(EvalRun.created_at.desc()).limit(1)).first()
    probe = db.scalars(
        select(WordProbeRun).order_by(WordProbeRun.created_at.desc()).limit(1)
    ).first()
    return Status(
        version=__version__,
        env=settings.env,
        git_sha=tag if _SHA.match(tag) else None,
        migration=_migration(db),
        latest_eval_run=(
            EvalRunRef(id=run.id, created_at=run.created_at, git_sha=run.git_sha) if run else None
        ),
        latest_probe_run=(
            ProbeRunRef(id=probe.id, created_at=probe.created_at, model=probe.model)
            if probe
            else None
        ),
        jobs=ops.heartbeats(db, now),
        stale_after_hours=int(ops.STALE_AFTER.total_seconds() // 3600),
        checked_at=now,
    )
