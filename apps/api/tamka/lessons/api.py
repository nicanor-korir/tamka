"""GET /v1/lessons/{id} and POST /v1/attempts (docs/05-API.md → Courses and lessons, Attempts)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from tamka.auth.session import (
    AppSettings,
    Csrf,
    CurrentLearner,
    DbSession,
    Learner,
    optional_learner,
)
from tamka.core.errors import ApiError
from tamka.lessons import service
from tamka.models import Attempt, Item, LessonCompletion, User, Verdict
from tamka.srs.cards import apply_lesson_run, review_lexemes
from tamka.srs.scheduler import get_scheduler
from tamka.storage import ObjectStore, get_object_store
from tamka.trust.provenance import CheckedBy, checked_by, item_origins, language_names

router = APIRouter(prefix="/v1", tags=["lessons"])
Store = Annotated[ObjectStore, Depends(get_object_store)]
MaybeLearner = Annotated[Learner | None, Depends(optional_learner)]


# ───────────── schemas ─────────────


class LessonInfo(BaseModel):
    id: str
    unit_id: str
    lang: str
    position: int
    title: str
    est_minutes: int


class LexemeRef(BaseModel):
    id: str


class Tile(BaseModel):
    id: str
    text: str
    key: str  # equal on the two tiles of a pair (instant feedback; server re-grades)


class PairTiles(BaseModel):
    left: list[Tile]
    right: list[Tile]


class AnswerKey(BaseModel):
    """Only with `?offline=1` (M7-02): enough for the client to grade provisionally offline. The
    server re-grades every attempt and logs only its own verdict (CLAUDE.md rule 8)."""

    correct: int | None = None  # choose_*: the index of the correct option AS SHOWN
    accepted: list[str] | None = None  # listen_type
    strict: bool | None = None  # listen_type: diacritics must match (item setting)


class ItemDTO(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"description": "No answers before the attempt, unless ?offline=1."}
    )

    id: str
    revision: int
    type: Literal["choose_meaning", "choose_target", "listen_type", "match_pairs", "speak_compare"]
    prompt: dict[str, Any]
    options: list[str] | None = None
    pairs: PairTiles | None = None
    audio_url: str | None = None
    audio_source: Literal["native", "synthetic"] | None = None
    audio_status: Literal["not_needed", "missing", "ready"]
    trust: Literal["verified", "pending_review", "ai_generated"]
    origin: Literal["person", "ai_assisted", "ai_generated", "unknown"]  # tamka.trust.provenance
    checked_by: CheckedBy | None = None  # verified items only (tamka.trust.provenance)
    lexemes: list[LexemeRef]
    answer_key: AnswerKey | None = None  # ?offline=1 only; match_pairs needs none (tile keys)


class ResumeOut(BaseModel):
    """The learner's unfinished run of this lesson: the player skips these items."""

    done_item_ids: list[str]


class LessonPayload(BaseModel):
    lesson: LessonInfo
    items: list[ItemDTO]
    lesson_session_id: str  # send back to /complete; carries the server's start time
    resume: ResumeOut | None = None  # omitted when there's no unfinished run to continue


class ChoiceAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choice: int = Field(ge=0, le=7)


class TextAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=200)


class TapsAnswer(BaseModel):
    """match_pairs: every tap in order, wrong ones included. Re-graded by the server."""

    model_config = ConfigDict(extra="forbid")
    taps: list[tuple[str, str]] = Field(max_length=40)


class AttemptIn(BaseModel):
    item_id: str = Field(max_length=64)
    item_revision: int = Field(ge=1)
    context: Literal["lesson", "review"]
    answer: ChoiceAnswer | TextAnswer | TapsAnswer
    latency_ms: int | None = Field(default=None, ge=0, le=3_600_000)
    hints_used: int = Field(default=0, ge=0, le=50)
    client_ts: datetime | None = None


class DiffOut(BaseModel):
    pos: int
    expected: str
    got: str


class LexemeOut(BaseModel):
    id: str
    text: str
    gloss_en: str


class CardUpdate(BaseModel):
    lexeme_id: str
    due: datetime


class AttemptResult(BaseModel):
    verdict: Literal["correct", "almost", "incorrect"]
    correct_answer: str | None
    tip: str | None
    diff: list[DiffOut]
    explanation: str | None
    lexemes: list[LexemeOut]
    hints_used: int  # the server's count (for match_pairs: wrong taps in the tap log)
    xp_delta: int
    # FSRS (M4-01): new due date per lexeme the item practises. Review answers only: lesson
    # answers return [] (their cards are written when the lesson is completed).
    card_updates: list[CardUpdate]


# ───────────── routes ─────────────


@router.get("/lessons/{lesson_id}", response_model=LessonPayload, response_model_exclude_none=True)
def get_lesson(
    lesson_id: str,
    db: DbSession,
    settings: AppSettings,
    store: Store,
    learner: MaybeLearner,
    offline: bool = False,
) -> Any:
    """The lesson's servable items. With a session and an unfinished run of this lesson (answers
    since the learner's last completion of it, within 24 h), the run continues: the token keeps
    the run's original start and `resume.done_item_ids` lists the items already finished.
    `?offline=1` adds each item's `answer_key` for provisional grading without a network (M7-02);
    the server still re-grades every attempt."""
    found = service.lesson_with_lang(db, lesson_id)
    if found is None:
        raise ApiError(404, "lesson_not_found", f"Lesson {lesson_id} does not exist")
    lesson, lang = found
    items = service.servable_items(db, lesson_id, settings)
    ids = [i.id for i in items]
    lexemes = service.lexeme_ids_by_item(db, ids)
    audio = service.best_audio_by_item(db, ids)
    origins = item_origins(db, ids)
    lang_name = language_names(db).get(lang, lang)
    resume = (
        service.unfinished_run(db, learner.column, learner.id, lesson_id, datetime.now(UTC))
        if learner is not None
        else None
    )
    payload: dict[str, Any] = {
        "lesson": {
            "id": lesson.id,
            "unit_id": lesson.unit_id,
            "lang": lang,
            "position": lesson.position,
            "title": lesson.title,
            "est_minutes": lesson.est_minutes,
        },
        "items": [
            service.item_dto(
                i,
                lexemes[i.id],
                audio.get(i.id),
                store,
                settings.session_secret,
                origins[i.id],
                checked_by(i.trust, i.reviewed_by, lang, lang_name),
                offline=offline,
            )
            for i in items
        ],
        "lesson_session_id": service.issue_lesson_session(
            settings.session_secret, lesson_id, resume.started_at if resume else None
        ),
    }
    if resume is not None:
        servable = set(ids)
        payload["resume"] = {"done_item_ids": [i for i in resume.done_item_ids if i in servable]}
    return payload


@router.post("/attempts", response_model=AttemptResult)
def post_attempt(
    body: AttemptIn,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],  # after the session check: no session → 401, then CSRF → 403
    db: DbSession,
    settings: AppSettings,
    app_version: Annotated[str | None, Header(alias="X-App-Version", max_length=32)] = None,
) -> AttemptResult:
    item = db.scalar(select(Item).where(Item.id == body.item_id, service.servable_item(settings)))
    if item is None:
        raise ApiError(404, "item_not_found", f"Item {body.item_id} does not exist")
    content = service.content_at_revision(db, item, body.item_revision)
    if content is None:
        raise ApiError(
            409, "revision_conflict", f"Item {item.id} has no revision {body.item_revision}"
        )

    strict = False
    if learner.kind == "user":
        user = db.get(User, learner.id)
        strict = bool(user and user.settings.get("strict_tildes", False))
    answer = body.answer.model_dump()
    try:
        graded = service.grade_attempt(
            content, answer, settings.session_secret, strict_setting=strict
        )
    except service.AnswerMismatch as exc:
        raise ApiError(400, "invalid_answer", str(exc)) from exc
    grade = graded.grade
    hints_used = graded.server_hints if graded.server_hints is not None else body.hints_used

    verdict = Verdict(grade.verdict.value)
    row = Attempt(
        **{learner.column: learner.id},
        item_id=item.id,
        item_revision=content.revision,
        context=body.context,
        answer=answer,
        verdict=verdict,
        latency_ms=body.latency_ms,
        hints_used=hints_used,
        client_ts=body.client_ts,
        app_version=app_version,
    )
    db.add(row)
    db.flush()
    # Lesson answers only log the attempt: their cards are written at lesson completion (owner
    # decision 2026-11-23). Review answers update the cards straight away.
    updates = (
        review_lexemes(
            db,
            learner,
            item.id,
            content.type,
            verdict,
            body.latency_ms,
            hints_used,
            row.id,
            get_scheduler(settings),
        )
        if body.context == "review"
        else []
    )
    db.commit()

    return AttemptResult(
        verdict=grade.verdict.value,
        correct_answer=grade.correct_answer,
        tip=grade.tip,
        diff=[DiffOut(pos=m.pos, expected=m.expected, got=m.got) for m in grade.diff],
        explanation=item.explanation,
        lexemes=[
            LexemeOut(id=lx.id, text=lx.text, gloss_en=lx.gloss_en)
            for lx in service.lexemes_for(db, item.id)
        ],
        hints_used=hints_used,
        xp_delta=1 if grade.accepted else 0,
        card_updates=[CardUpdate(lexeme_id=u.lexeme_id, due=u.due) for u in updates],
    )


class CompleteIn(BaseModel):
    duration_ms: int = Field(ge=0, le=6 * 3600 * 1000)
    lesson_session_id: str = Field(min_length=10, max_length=400)


class NewWordOut(BaseModel):
    lexeme: LexemeOut
    next_review_at: datetime


class LessonComplete(BaseModel):
    xp: int
    accuracy: float = Field(ge=0, le=1)
    duration_ms: int
    new_words: list[NewWordOut]
    streak: int | None  # M3-05


@router.post("/lessons/{lesson_id}/complete", response_model=LessonComplete)
def complete_lesson(
    lesson_id: str,
    body: CompleteIn,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
) -> LessonComplete:
    if service.lesson_with_lang(db, lesson_id) is None:
        raise ApiError(404, "lesson_not_found", f"Lesson {lesson_id} does not exist")
    try:
        started = service.read_lesson_session(
            settings.session_secret, body.lesson_session_id, lesson_id
        )
    except service.InvalidLessonSession as exc:
        raise ApiError(400, "invalid_lesson_session", str(exc)) from exc
    # The run's window opens 30 s before the server's start time (API vs DB clock skew), but
    # never before this learner's previous completion of the lesson, so a quick replay doesn't
    # absorb the last run's answers.
    owner = getattr(LessonCompletion, learner.column)
    previous = db.scalar(
        select(func.max(LessonCompletion.completed_at)).where(
            owner == learner.id,
            LessonCompletion.lesson_id == lesson_id,
            LessonCompletion.completed_at < started,
        )
    )
    since = started - service.LESSON_SESSION_SLACK
    if previous is not None and previous > since:
        since = previous
    rows = service.run_attempts(db, learner.column, learner.id, lesson_id, since)
    if not rows:
        raise ApiError(400, "no_attempts", "No answers for this lesson in this session.")
    scheduler = get_scheduler(settings)

    already = db.scalar(
        select(LessonCompletion.id).where(
            owner == learner.id,
            LessonCompletion.lesson_id == lesson_id,
            LessonCompletion.completed_at >= started,
        )
    )
    if already is None:
        # Cards for every lexeme of the run, in one batch (owner decision 2026-11-23). A retried
        # request mustn't review the cards (or record the lesson) twice.
        apply_lesson_run(db, learner, rows, scheduler)
    summary = service.summarize_run(db, learner.column, learner.id, rows, since, scheduler)
    assert summary is not None  # rows is not empty
    if already is None:
        db.add(
            LessonCompletion(
                **{learner.column: learner.id},
                lesson_id=lesson_id,
                xp=summary.xp,
                accuracy=summary.accuracy,
                duration_ms=body.duration_ms,
            )
        )
        db.commit()

    return LessonComplete(
        xp=summary.xp,
        accuracy=summary.accuracy,
        duration_ms=body.duration_ms,
        new_words=[
            NewWordOut(
                lexeme=LexemeOut(id=w.lexeme.id, text=w.lexeme.text, gloss_en=w.lexeme.gloss_en),
                next_review_at=w.next_review_at,
            )
            for w in summary.new_words
        ],
        streak=None,
    )
