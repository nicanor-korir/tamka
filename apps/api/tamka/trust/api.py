"""Trust loop routes (M5-02..04): reviewer queue and decisions, reports, learner notifications.

docs/05-API.md → Trust loop.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.orm import Session

from tamka.analytics.events import AnalyticsDep, lesson_ref
from tamka.auth.roles import CurrentReviewer
from tamka.auth.session import AppSettings, Csrf, CurrentLearner, DbSession
from tamka.core.errors import ApiError
from tamka.core.ratelimit import RateLimiter, client_ip
from tamka.lessons import service as lessons
from tamka.models import (
    ITEM_TASK_KINDS,
    LEXEME_TASK_KINDS,
    DecisionKind,
    Item,
    ItemLexeme,
    Language,
    Lexeme,
    Report,
    ReviewDecision,
    ReviewTask,
    TrustStatus,
)
from tamka.storage import ObjectStore, get_object_store
from tamka.trust import lexemes as lexeme_review
from tamka.trust import service
from tamka.trust.provenance import (
    CheckedBy,
    Origin,
    checked_by,
    item_origins,
    language_names,
    lexeme_origin,
)
from tamka.trust.reasons import REASONS, REPORT_REASONS
from tamka.trust.service import DecisionError
from tamka.voice.api import VoiceInfo, item_voice_info, voice_info
from tamka.voice.service import lexeme_target

router = APIRouter(prefix="/v1", tags=["trust"])
Store = Annotated[ObjectStore, Depends(get_object_store)]

report_limiter = RateLimiter(limit=20, window_s=24 * 3600)
# S-01: per IP too (REPORTS_PER_DAY_PER_IP), so fresh guests can't multiply the per-learner cap.
report_ip_limiter = RateLimiter(limit=60, window_s=24 * 3600)
suggest_limiter = RateLimiter(limit=30, window_s=24 * 3600)


def _decision_error(exc: DecisionError) -> ApiError:
    if isinstance(exc, lexeme_review.DuplicateLexeme):
        return ApiError(exc.status, exc.code, exc.message, extra={"lexeme_id": exc.existing_id})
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


TaskKindName = Literal["new_content", "learner_report", "revision", "lexeme", "new_lexeme"]


class TaskSummary(BaseModel):
    id: uuid.UUID
    kind: TaskKindName
    item_id: str | None
    lexeme_id: str | None = None  # lexeme tasks (kind lexeme | new_lexeme, M7-07)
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


class LexemeReview(BaseModel):
    """The word a lexeme task is about (M7-07)."""

    id: str
    lang: str
    revision: int
    text: str
    gloss_en: str
    gloss_sw: str | None
    pos: str | None
    dialect: str | None
    register_: str = Field(serialization_alias="register")  # `register` shadows BaseModel
    notes: str | None
    sources: list[str]
    origin: Origin
    trust: str
    checked_by: CheckedBy | None = None
    suggested: bool  # suggested in the reviewer desk
    # P3: an AI candidate word only a lead for the language can verify (Nandi candidates).
    needs_lead: bool = False


class UsedBy(BaseModel):
    """A lesson item that practises the word."""

    id: str
    type: str
    preview: str
    trust: str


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
    item: ItemFull | None  # null for a lexeme task
    lexeme: LexemeReview | None = None  # set for a lexeme task
    used_by: list[UsedBy] = Field(default_factory=list)  # lexeme task: items using the word
    lexemes: list[LexemeFull]
    provenance: dict[str, Any]
    checks: dict[str, Any]
    history: list[HistoryEntry]
    reports: list[ReportOut]
    dialects: list[str]
    # The recorder (M7-08; words too, P2): what to read, your consent and your recording.
    voice: VoiceInfo | None = None


class DecisionIn(BaseModel):
    decision: Literal["approve", "edit", "reject", "skip"]
    dialect: str | None = Field(default=None, max_length=32)
    correction: dict[str, Any] | None = None
    reasons: list[str] = Field(default_factory=list, max_length=len(REASONS))

    @field_validator("reasons")
    @classmethod
    def _reasons(cls, v: list[str]) -> list[str]:
        bad = [r for r in v if r not in REASONS]
        if bad:
            raise ValueError(f"unknown reasons {bad}; use {list(REASONS)}")
        return v


class DecisionOut(BaseModel):
    target: Literal["item", "lexeme"]  # item_trust / item_revision describe this target
    task_status: str
    item_trust: str
    item_revision: int
    approvals: int
    approvals_needed: int
    new_task_id: uuid.UUID | None = None


class SuggestionIn(BaseModel):
    """POST /reviewer/lexemes: "Suggest a word" (M7-07). Validated again (NFC) in the service."""

    lang: str = Field(max_length=16)
    text: str = Field(min_length=1, max_length=lexeme_review.TEXT_MAX)
    gloss_en: str = Field(min_length=1, max_length=lexeme_review.GLOSS_MAX)
    pos: str | None = Field(default=None, max_length=32)
    dialect: str | None = Field(default=None, max_length=lexeme_review.DIALECT_MAX)
    register_: Literal["neutral", "informal", "vulgar"] = Field(default="neutral", alias="register")
    example: str | None = Field(default=None, max_length=lexeme_review.GLOSS_MAX)
    notes: str | None = Field(default=None, max_length=lexeme_review.NOTES_MAX)


class SuggestionOut(BaseModel):
    lexeme_id: str
    task_id: uuid.UUID
    trust: str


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


def _lexeme_summary(db: Session, task: ReviewTask) -> TaskSummary:
    lexeme = db.get(Lexeme, task.lexeme_id) if task.lexeme_id else None
    got, needed = 0, 2
    if lexeme is not None:
        got, _ = service.approvals(db, task, lexeme.revision)
        needed = lexeme_review.required_lexeme_approvals(lexeme)
    return TaskSummary(
        id=task.id,
        kind=task.kind.value,
        item_id=None,
        lexeme_id=task.lexeme_id,
        lang=task.lang,
        priority=task.priority,
        created_at=task.created_at,
        reports=0,
        preview=lexeme.text if lexeme else "",
        item_type=None,
        approvals=got,
        approvals_needed=needed,
        title=lexeme.text if lexeme else "",
        title_lang=LANG_TAGS.get(task.lang, task.lang),
        subtitle_en=lexeme.gloss_en if lexeme else "",
        origin=lexeme_origin(lexeme.sources) if lexeme else "unknown",
    )


def _summary(db: Session, task: ReviewTask) -> TaskSummary:
    if task.item_id is None and task.lexeme_id is not None:
        return _lexeme_summary(db, task)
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
    kind: Literal["item", "lexeme"] | None = None,
) -> Queue:
    """Open tasks in the reviewer's languages: priority first (learner reports), then lesson
    items before words, then oldest. Tasks this reviewer already decided (incl. skipped) and
    words they suggested are left out, except in languages where they're a lead (a lead may
    decide their own suggestion). `kind` narrows to lesson items or to words (lexeme and
    new_lexeme tasks).

    Items before words (2026-11-24): a candidate batch adds up to 30 word tasks at a time, and
    hundreds of them would otherwise bury the few lesson items, including a correction's
    revision task waiting for its second approval."""
    if lang is not None:
        reviewer.check(lang)
        langs = [lang]
    else:
        langs = list(reviewer.languages)
    decided = select(ReviewDecision.task_id).where(ReviewDecision.reviewer_id == reviewer.user_id)
    # Words you suggested are checked by someone else (M7-07), unless you're a lead for the
    # language (owner decision 2026-11-23: a lead may approve their own suggestion).
    suggested = select(Lexeme.id).where(Lexeme.suggested_by == reviewer.user_id)
    stmt = (
        select(ReviewTask)
        .where(
            ReviewTask.status == "open",
            ReviewTask.id.not_in(decided),
            or_(
                ReviewTask.lexeme_id.is_(None),
                ReviewTask.lexeme_id.not_in(suggested),
                ReviewTask.lang.in_(sorted(reviewer.leads)),
            ),
        )
        .order_by(
            ReviewTask.priority.desc(),
            case((ReviewTask.kind.in_(ITEM_TASK_KINDS), 0), else_=1),
            ReviewTask.created_at,
            ReviewTask.id,
        )
        .limit(limit)
    )
    if not (reviewer.is_admin and lang is None):
        stmt = stmt.where(ReviewTask.lang.in_(langs))
    if kind == "item":
        stmt = stmt.where(ReviewTask.kind.in_(ITEM_TASK_KINDS))
    elif kind == "lexeme":
        stmt = stmt.where(ReviewTask.kind.in_(LEXEME_TASK_KINDS))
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
    if task.item_id is None and task.lexeme_id is not None:
        return _lexeme_task_detail(db, store, reviewer, task)
    item = db.get(Item, task.item_id) if task.item_id else None
    if item is None:
        raise ApiError(404, "item_not_found", "The task's item no longer exists.")
    audio = lessons.best_audio_by_item(db, [item.id], native_only=False).get(item.id)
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
        voice=item_voice_info(db, store, reviewer.user_id, item, lead=task.lang in reviewer.leads),
    )


def _lexeme_task_detail(
    db: Session, store: ObjectStore, reviewer: Any, task: ReviewTask
) -> TaskDetail:
    lexeme = db.get(Lexeme, task.lexeme_id)
    if lexeme is None:
        raise ApiError(404, "lexeme_not_found", "The task's word no longer exists.")
    names = language_names(db)
    items = db.scalars(
        select(Item)
        .join(ItemLexeme, ItemLexeme.item_id == Item.id)
        .where(ItemLexeme.lexeme_id == lexeme.id)
        .order_by(Item.lesson_id, Item.position)
    ).all()
    history = db.scalars(
        select(ReviewDecision)
        .join(ReviewTask, ReviewTask.id == ReviewDecision.task_id)
        .where(ReviewTask.lexeme_id == lexeme.id)
        .order_by(ReviewDecision.created_at)
    ).all()
    return TaskDetail(
        task=_summary(db, task),
        item=None,
        lexeme=LexemeReview(
            id=lexeme.id,
            lang=lexeme.lang,
            revision=lexeme.revision,
            text=lexeme.text,
            gloss_en=lexeme.gloss_en,
            gloss_sw=lexeme.gloss_sw,
            pos=lexeme.pos,
            dialect=lexeme.dialect,
            register_=lexeme.register,
            notes=lexeme.notes,
            sources=lexeme.sources,
            origin=lexeme_origin(lexeme.sources),
            trust=lexeme.trust.value,
            checked_by=checked_by(
                lexeme.trust, lexeme.reviewed_by, lexeme.lang, names.get(lexeme.lang, lexeme.lang)
            ),
            suggested=lexeme.suggested_by is not None,
            needs_lead=lexeme_review.lexeme_needs_lead(lexeme),
        ),
        used_by=[
            UsedBy(id=i.id, type=i.type.value, preview=_preview(i), trust=i.trust.value)
            for i in items
        ],
        lexemes=[],
        provenance=dict(lexeme.provenance),  # P3: an AI candidate's model, topic, run, …
        checks={},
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
        reports=[],
        dialects=sorted(reviewer.languages.get(task.lang, {"standard"})),
        # P2: words can be recorded too; their clip also plays for items that say the word.
        voice=voice_info(
            db, store, reviewer.user_id, lexeme_target(lexeme), lead=task.lang in reviewer.leads
        ),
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
        target="lexeme" if task.item_id is None and task.lexeme_id is not None else "item",
        task_status=result.task_status,
        item_trust=result.item_trust.value,
        item_revision=result.item_revision,
        approvals=result.approvals,
        approvals_needed=result.approvals_needed,
        new_task_id=result.new_task_id,
    )


@router.post("/reviewer/lexemes", response_model=SuggestionOut, status_code=201)
def suggest_word(
    body: SuggestionIn,
    reviewer: CurrentReviewer,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
) -> SuggestionOut:
    """Suggest a word (M7-07): a pending_review lexeme in one of your languages, with a
    `new_lexeme` task that another reviewer decides. Reviewers only (docs/05 → Trust loop)."""
    reviewer.check(body.lang)
    if db.get(Language, body.lang) is None:
        raise ApiError(404, "language_not_found", f"Language {body.lang} does not exist")
    dialects = reviewer.languages.get(body.lang, set())
    dialect = body.dialect
    if dialect is None:
        dialect = "standard" if not dialects or "standard" in dialects else sorted(dialects)[0]
    elif not reviewer.is_admin and dialect not in dialects:
        raise ApiError(403, "language_not_assigned", f"You don't review {body.lang}/{dialect}.")
    if not suggest_limiter.allow(f"user:{reviewer.user_id}"):
        raise ApiError(429, "rate_limited", "That's a lot of words today. Thank you! Try tomorrow.")
    try:
        lexeme, task = lexeme_review.suggest_lexeme(
            db,
            reviewer.user_id,
            body.lang,
            {
                "text": body.text,
                "gloss_en": body.gloss_en,
                "pos": body.pos,
                "dialect": dialect,
                "register": body.register_,
                "notes": body.notes,
            },
            example=body.example,
        )
    except DecisionError as exc:
        db.rollback()
        if exc.code == "invalid_correction":
            raise ApiError(400, "validation_error", exc.message) from exc
        raise _decision_error(exc) from exc
    db.commit()
    return SuggestionOut(lexeme_id=lexeme.id, task_id=task.id, trust=lexeme.trust.value)


# ───────────── learners: reports and notifications ─────────────


@router.post("/reports", response_model=ReportCreated, status_code=201)
def create_report(
    body: ReportIn,
    request: Request,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
    analytics: AnalyticsDep,
) -> ReportCreated:
    ip = client_ip(request, settings.trusted_proxy_hops)
    if not report_limiter.allow(f"{learner.kind}:{learner.id}") or not report_ip_limiter.allow(
        f"ip:{ip}", limit=settings.reports_per_day_per_ip
    ):
        raise ApiError(
            429, "rate_limited", "That's a lot of reports today. Thank you! Try tomorrow."
        )
    item = db.get(Item, body.item_id, with_for_update=True)
    if item is None or item.trust is TrustStatus.rejected:
        raise ApiError(404, "item_not_found", f"Item {body.item_id} does not exist")
    report, task, _pulled = service.file_report(
        db, item, learner.column, learner.id, body.reason, body.details
    )
    # M7-03: the reason code only; the details (free text) are never copied.
    analytics.emit(
        db,
        learner,
        "report_sent",
        ref=lesson_ref(db, item.lesson_id),
        item_id=item.id,
        item_type=item.type.value,
        reason=body.reason,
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
