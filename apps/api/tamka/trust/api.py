"""Trust loop routes (M5-02..04): reviewer queue and decisions, reports, learner notifications.

docs/05-API.md → Trust loop.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from tamka.auth.roles import CurrentReviewer
from tamka.auth.session import AppSettings, Csrf, CurrentLearner, DbSession
from tamka.core.errors import ApiError
from tamka.core.ratelimit import RateLimiter
from tamka.lessons import service as lessons
from tamka.models import (
    DecisionKind,
    Item,
    ItemLexeme,
    Lexeme,
    Report,
    ReviewDecision,
    ReviewTask,
    TrustStatus,
)
from tamka.storage import ObjectStore, get_object_store
from tamka.trust import service
from tamka.trust.provenance import (
    CheckedBy,
    Origin,
    checked_by,
    item_origins,
    language_names,
    lexeme_origin,
)
from tamka.trust.service import DecisionError

router = APIRouter(prefix="/v1", tags=["trust"])
Store = Annotated[ObjectStore, Depends(get_object_store)]

REASONS = ("wrong_word", "unnatural", "wrong_dialect", "spelling", "offensive", "audio")
REPORT_REASONS = (*REASONS, "other")
report_limiter = RateLimiter(limit=20, window_s=24 * 3600)


def _decision_error(exc: DecisionError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message)


def _preview(item: Item) -> str:
    p = item.prompt
    for key in ("text", "text_en", "hint_en", "instruction"):
        if isinstance(p.get(key), str):
            return str(p[key])
    return item.id


LANG_TAGS = {"kln-nandi": "kln"}  # BCP 47-ish tags for the `lang` attribute (docs/08)


def queue_title(item: Item, glosses: list[str]) -> tuple[str, str]:
    """(target-language title, English meaning) for a queue card (owner review 2026-11-22)."""
    p, a = item.prompt, item.answer
    kind = item.type.value
    if kind == "choose_meaning":
        options = a.get("options", [])
        meaning = options[a["correct"]] if options else ", ".join(glosses)
        return str(p.get("text", "")), str(meaning)
    if kind == "choose_target":
        options = a.get("options", [])
        return str(options[a["correct"]]) if options else "", str(p.get("text_en", ""))
    if kind == "listen_type":
        accepted = a.get("accepted", [])
        return str(accepted[0]) if accepted else "", str(p.get("hint_en") or ", ".join(glosses))
    if kind == "match_pairs":
        pairs = a.get("pairs", [])
        return (
            "Match: " + ", ".join(str(left) for left, _ in pairs[:3]),
            ", ".join(str(right) for _, right in pairs[:3]),
        )
    return _preview(item), ", ".join(glosses)


# ───────────── schemas ─────────────


class TaskSummary(BaseModel):
    id: uuid.UUID
    kind: Literal["new_content", "learner_report", "revision"]
    item_id: str | None
    lang: str
    priority: int
    created_at: datetime
    reports: int
    preview: str
    item_type: str | None
    approvals: int
    approvals_needed: int
    title: str  # target-language text
    title_lang: str  # for the `lang` attribute
    subtitle_en: str  # the English meaning
    origin: Origin


class Queue(BaseModel):
    tasks: list[TaskSummary]
    languages: dict[str, list[str]]
    leads: list[str]  # languages where you're a lead reviewer (your approval counts as two)


class LexemeFull(BaseModel):
    id: str
    text: str
    gloss_en: str
    dialect: str | None
    sources: list[str]
    origin: Origin
    trust: str
    checked_by: CheckedBy | None = None


class ItemFull(BaseModel):
    id: str
    revision: int
    type: str
    prompt: dict[str, Any]
    answer: dict[str, Any]
    explanation: str | None
    trust: str
    origin: Origin
    checked_by: CheckedBy | None = None
    audio_url: str | None = None
    audio_source: str | None = None


class HistoryEntry(BaseModel):
    reviewer: Literal["you", "another reviewer"]
    decision: str
    dialect: str | None
    reasons: list[str]
    item_revision: int | None
    created_at: datetime


class ReportOut(BaseModel):
    reason: str
    details: str | None
    created_at: datetime


class TaskDetail(BaseModel):
    task: TaskSummary
    item: ItemFull
    lexemes: list[LexemeFull]
    provenance: dict[str, Any]
    checks: dict[str, Any]
    history: list[HistoryEntry]
    reports: list[ReportOut]
    dialects: list[str]


class DecisionIn(BaseModel):
    decision: Literal["approve", "edit", "reject", "skip"]
    dialect: str | None = Field(default=None, max_length=32)
    correction: dict[str, Any] | None = None
    reasons: list[str] = Field(default_factory=list, max_length=6)

    @field_validator("reasons")
    @classmethod
    def _reasons(cls, v: list[str]) -> list[str]:
        bad = [r for r in v if r not in REASONS]
        if bad:
            raise ValueError(f"unknown reasons {bad}; use {list(REASONS)}")
        return v


class DecisionOut(BaseModel):
    task_status: str
    item_trust: str
    item_revision: int
    approvals: int
    approvals_needed: int
    new_task_id: uuid.UUID | None = None


class ReportIn(BaseModel):
    item_id: str = Field(max_length=64)
    reason: str
    details: str | None = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason(cls, v: str) -> str:
        if v not in REPORT_REASONS:
            raise ValueError(f"reason must be one of {list(REPORT_REASONS)}")
        return v


class ReportCreated(BaseModel):
    report_id: uuid.UUID
    task_id: uuid.UUID


class Notification(BaseModel):
    id: uuid.UUID
    item_id: str
    reason: str
    resolution: Literal["kept", "corrected", "removed"]
    resolved_at: datetime
    message: str


class Notifications(BaseModel):
    notifications: list[Notification]


class SeenIn(BaseModel):
    ids: list[uuid.UUID] = Field(max_length=100)


# ───────────── reviewer ─────────────


def _summary(db: Session, task: ReviewTask) -> TaskSummary:
    item = db.get(Item, task.item_id) if task.item_id else None
    reports = db.scalar(select(func.count()).select_from(Report).where(Report.task_id == task.id))
    got, needed = 0, 2
    title, subtitle = "", ""
    origin: Origin = "unknown"
    if item is not None:
        got, _ = service.approvals(db, task, item.revision)
        needed = service.required_approvals(db, item.id)
        glosses = list(
            db.scalars(
                select(Lexeme.gloss_en)
                .join(ItemLexeme, ItemLexeme.lexeme_id == Lexeme.id)
                .where(ItemLexeme.item_id == item.id)
                .order_by(Lexeme.id)
            )
        )
        title, subtitle = queue_title(item, glosses)
        origin = item_origins(db, [item.id])[item.id]
    return TaskSummary(
        id=task.id,
        kind=task.kind.value,
        item_id=task.item_id,
        lang=task.lang,
        priority=task.priority,
        created_at=task.created_at,
        reports=int(reports or 0),
        preview=_preview(item) if item else "",
        item_type=item.type.value if item else None,
        approvals=got,
        approvals_needed=needed,
        title=title,
        title_lang=LANG_TAGS.get(task.lang, task.lang),
        subtitle_en=subtitle,
        origin=origin,
    )


@router.get("/reviewer/queue", response_model=Queue)
def reviewer_queue(
    reviewer: CurrentReviewer,
    db: DbSession,
    lang: Annotated[str | None, Query(max_length=16)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Queue:
    """Open tasks in the reviewer's languages: priority first, then oldest. Tasks this
    reviewer already decided (incl. skipped) are left out."""
    if lang is not None:
        reviewer.check(lang)
        langs = [lang]
    else:
        langs = list(reviewer.languages)
    decided = select(ReviewDecision.task_id).where(ReviewDecision.reviewer_id == reviewer.user_id)
    stmt = (
        select(ReviewTask)
        .where(ReviewTask.status == "open", ReviewTask.id.not_in(decided))
        .order_by(ReviewTask.priority.desc(), ReviewTask.created_at, ReviewTask.id)
        .limit(limit)
    )
    if not (reviewer.is_admin and lang is None):
        stmt = stmt.where(ReviewTask.lang.in_(langs))
    tasks = db.scalars(stmt).all()
    return Queue(
        tasks=[_summary(db, t) for t in tasks],
        languages={k: sorted(v) for k, v in reviewer.languages.items()},
        leads=sorted(reviewer.leads),
    )


def _task_for(db: Session, reviewer: Any, task_id: uuid.UUID) -> ReviewTask:
    task = db.get(ReviewTask, task_id)
    if task is None:
        raise ApiError(404, "task_not_found", "No such review task.")
    reviewer.check(task.lang)
    return task


@router.get("/reviewer/tasks/{task_id}", response_model=TaskDetail)
def reviewer_task(
    task_id: uuid.UUID, reviewer: CurrentReviewer, db: DbSession, store: Store
) -> TaskDetail:
    task = _task_for(db, reviewer, task_id)
    item = db.get(Item, task.item_id) if task.item_id else None
    if item is None:
        raise ApiError(404, "item_not_found", "The task's item no longer exists.")
    audio = lessons.best_audio_by_item(db, [item.id]).get(item.id)
    lexemes = db.scalars(
        select(Lexeme)
        .join(ItemLexeme, ItemLexeme.lexeme_id == Lexeme.id)
        .where(ItemLexeme.item_id == item.id)
        .order_by(Lexeme.id)
    ).all()
    history = db.scalars(
        select(ReviewDecision)
        .join(ReviewTask, ReviewTask.id == ReviewDecision.task_id)
        .where(ReviewTask.item_id == item.id)
        .order_by(ReviewDecision.created_at)
    ).all()
    reports = db.scalars(
        select(Report).where(Report.item_id == item.id).order_by(Report.created_at.desc())
    ).all()
    names = language_names(db)
    return TaskDetail(
        task=_summary(db, task),
        item=ItemFull(
            id=item.id,
            revision=item.revision,
            type=item.type.value,
            prompt=item.prompt,
            answer=item.answer,
            explanation=item.explanation,
            trust=item.trust.value,
            origin=item_origins(db, [item.id])[item.id],
            checked_by=checked_by(
                item.trust, item.reviewed_by, task.lang, names.get(task.lang, task.lang)
            ),
            audio_url=store.presigned_get_url(audio.storage_key) if audio else None,
            audio_source=audio.source.value if audio else None,
        ),
        lexemes=[
            LexemeFull(
                id=lx.id,
                text=lx.text,
                gloss_en=lx.gloss_en,
                dialect=lx.dialect,
                sources=lx.sources,
                origin=lexeme_origin(lx.sources),
                trust=lx.trust.value,
                checked_by=checked_by(
                    lx.trust, lx.reviewed_by, lx.lang, names.get(lx.lang, lx.lang)
                ),
            )
            for lx in lexemes
        ],
        provenance=dict(item.provenance),
        checks=dict(item.provenance.get("checks", {})),
        history=[
            HistoryEntry(
                reviewer="you" if d.reviewer_id == reviewer.user_id else "another reviewer",
                decision=d.decision.value,
                dialect=d.dialect,
                reasons=d.reasons,
                item_revision=d.item_revision,
                created_at=d.created_at,
            )
            for d in history
        ],
        reports=[
            ReportOut(reason=r.reason, details=r.details, created_at=r.created_at) for r in reports
        ],
        dialects=sorted(reviewer.languages.get(task.lang, {"standard"})),
    )


@router.post("/reviewer/tasks/{task_id}/decision", response_model=DecisionOut)
def reviewer_decision(
    task_id: uuid.UUID,
    body: DecisionIn,
    reviewer: CurrentReviewer,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
) -> DecisionOut:
    task = db.get(ReviewTask, task_id, with_for_update=True)
    if task is None:
        raise ApiError(404, "task_not_found", "No such review task.")
    reviewer.check(task.lang)
    if body.dialect is not None and not reviewer.is_admin:
        allowed = reviewer.languages.get(task.lang, set())
        if body.dialect not in allowed:
            raise ApiError(
                403, "language_not_assigned", f"You don't review {task.lang}/{body.dialect}."
            )
    if body.decision == "reject" and not body.reasons:
        raise ApiError(400, "validation_error", "A reject needs at least one reason.")
    try:
        result = service.decide(
            db,
            task,
            reviewer.user_id,
            DecisionKind(body.decision),
            body.dialect,
            body.reasons,
            body.correction,
        )
    except DecisionError as exc:
        db.rollback()
        raise _decision_error(exc) from exc
    db.commit()
    return DecisionOut(
        task_status=result.task_status,
        item_trust=result.item_trust.value,
        item_revision=result.item_revision,
        approvals=result.approvals,
        approvals_needed=result.approvals_needed,
        new_task_id=result.new_task_id,
    )


# ───────────── learners: reports and notifications ─────────────


@router.post("/reports", response_model=ReportCreated, status_code=201)
def create_report(
    body: ReportIn,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
) -> ReportCreated:
    if not report_limiter.allow(f"{learner.kind}:{learner.id}"):
        raise ApiError(
            429, "rate_limited", "That's a lot of reports today. Thank you! Try tomorrow."
        )
    item = db.get(Item, body.item_id, with_for_update=True)
    if item is None or item.trust is TrustStatus.rejected:
        raise ApiError(404, "item_not_found", f"Item {body.item_id} does not exist")
    report, task, _pulled = service.file_report(
        db, item, learner.column, learner.id, body.reason, body.details
    )
    db.commit()
    return ReportCreated(report_id=report.id, task_id=task.id)


_MESSAGES = {
    "kept": "A reviewer checked the item you reported and kept it as it was.",
    "corrected": "A reviewer corrected the item you reported. Thank you!",
    "removed": "A reviewer removed the item you reported from lessons. Thank you!",
}


@router.get("/notifications", response_model=Notifications)
def notifications(learner: CurrentLearner, db: DbSession) -> Notifications:
    """Resolved reports the learner hasn't seen yet (M5-04 in-app note)."""
    owner = Report.user_id if learner.kind == "user" else Report.guest_id
    rows = db.scalars(
        select(Report)
        .where(owner == learner.id, Report.resolved_at.is_not(None), Report.seen_at.is_(None))
        .order_by(Report.resolved_at.desc())
    ).all()
    return Notifications(
        notifications=[
            Notification(
                id=r.id,
                item_id=r.item_id,
                reason=r.reason,
                resolution=r.resolution,  # type: ignore[arg-type]
                resolved_at=r.resolved_at,  # type: ignore[arg-type]
                message=_MESSAGES[r.resolution or "kept"],
            )
            for r in rows
        ]
    )


@router.post("/notifications/seen", status_code=204)
def notifications_seen(
    body: SeenIn, learner: CurrentLearner, _csrf: Annotated[None, Csrf], db: DbSession
) -> Response:
    owner = Report.user_id if learner.kind == "user" else Report.guest_id
    db.execute(
        update(Report)
        .where(owner == learner.id, Report.id.in_(body.ids))
        .values(seen_at=datetime.now(UTC))
    )
    db.commit()
    return Response(status_code=204)
