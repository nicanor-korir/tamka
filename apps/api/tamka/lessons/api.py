"""GET /v1/lessons/{id} and POST /v1/attempts (docs/05-API.md → Courses and lessons, Attempts)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field

from tamka.auth.session import AppSettings, Csrf, CurrentLearner, DbSession
from tamka.core.errors import ApiError
from tamka.lessons import service
from tamka.models import Attempt, Item, User, Verdict
from tamka.storage import ObjectStore, get_object_store

router = APIRouter(prefix="/v1", tags=["lessons"])
Store = Annotated[ObjectStore, Depends(get_object_store)]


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


class PairTiles(BaseModel):
    left: list[Tile]
    right: list[Tile]


class ItemDTO(BaseModel):
    model_config = ConfigDict(json_schema_extra={"description": "No answers before the attempt."})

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
    lexemes: list[LexemeRef]


class LessonPayload(BaseModel):
    lesson: LessonInfo
    items: list[ItemDTO]


class ChoiceAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choice: int = Field(ge=0, le=7)


class TextAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=200)


class PairsAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pairs: list[tuple[str, str]] = Field(max_length=8)


class AttemptIn(BaseModel):
    item_id: str = Field(max_length=64)
    item_revision: int = Field(ge=1)
    context: Literal["lesson", "review"]
    answer: ChoiceAnswer | TextAnswer | PairsAnswer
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
    xp_delta: int
    card_updates: list[CardUpdate]  # filled by FSRS in M4-01


# ───────────── routes ─────────────


@router.get("/lessons/{lesson_id}", response_model=LessonPayload, response_model_exclude_none=True)
def get_lesson(lesson_id: str, db: DbSession, settings: AppSettings, store: Store) -> Any:
    found = service.lesson_with_lang(db, lesson_id)
    if found is None:
        raise ApiError(404, "lesson_not_found", f"Lesson {lesson_id} does not exist")
    lesson, lang = found
    items = service.servable_items(db, lesson_id, settings)
    ids = [i.id for i in items]
    lexemes = service.lexeme_ids_by_item(db, ids)
    audio = service.best_audio_by_item(db, ids)
    return {
        "lesson": {
            "id": lesson.id,
            "unit_id": lesson.unit_id,
            "lang": lang,
            "position": lesson.position,
            "title": lesson.title,
            "est_minutes": lesson.est_minutes,
        },
        "items": [
            service.item_dto(i, lexemes[i.id], audio.get(i.id), store, settings.session_secret)
            for i in items
        ],
    }


@router.post("/attempts", response_model=AttemptResult)
def post_attempt(
    body: AttemptIn,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],  # after the session check: no session → 401, then CSRF → 403
    db: DbSession,
    settings: AppSettings,
    app_version: Annotated[str | None, Header(alias="X-App-Version", max_length=32)] = None,
) -> AttemptResult:
    item = db.get(Item, body.item_id)
    if item is None or item.trust not in service.servable_trust(settings):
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
        grade = service.grade_attempt(
            content, answer, settings.session_secret, strict_setting=strict
        )
    except service.AnswerMismatch as exc:
        raise ApiError(400, "invalid_answer", str(exc)) from exc

    db.add(
        Attempt(
            **{learner.column: learner.id},
            item_id=item.id,
            item_revision=content.revision,
            context=body.context,
            answer=answer,
            verdict=Verdict(grade.verdict.value),
            latency_ms=body.latency_ms,
            hints_used=body.hints_used,
            client_ts=body.client_ts,
            app_version=app_version,
        )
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
        xp_delta=1 if grade.accepted else 0,
        card_updates=[],
    )
