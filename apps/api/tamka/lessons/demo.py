"""`GET /v1/demo/item`: the landing page's playable sample (design pass, owner 2026-11-23).

One verified choose_meaning item, served like a lesson item but *with* its answer key, because
the landing page grades it in the browser and logs nothing: no session, no `POST /attempts`, no
analytics. That's safe for the same reason as the offline key (docs/05 → Offline answer key): the
item is public course content and nothing is recorded, so a visitor who reads the key only fools
themselves. Server-side grading (CLAUDE.md rule 8) is untouched: every graded *attempt* still
goes through `POST /attempts`, which never sees this demo.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select

from tamka.account.settings import hears_native_only
from tamka.auth.session import AppSettings, DbSession, Learner, optional_learner
from tamka.core.errors import ApiError
from tamka.lessons import service
from tamka.models import ExerciseType, Item, Language, Lesson, Unit
from tamka.storage import ObjectStore, get_object_store
from tamka.trust.provenance import CheckedBy, checked_by, item_origins

router = APIRouter(prefix="/v1", tags=["lessons"])
Store = Annotated[ObjectStore, Depends(get_object_store)]
MaybeLearner = Annotated[Learner | None, Depends(optional_learner)]

AVAILABLE = {"core": 0, "beta": 1}  # languages a visitor can start (not coming_soon)


class DemoLesson(BaseModel):
    id: str
    title: str
    unit_title: str
    lang: str
    lang_name: str
    est_minutes: int


class DemoItem(BaseModel):
    id: str
    revision: int
    type: Literal["choose_meaning"]
    text: str  # prompt.text, NFC
    options: list[str]  # shuffled like a lesson item (HMAC permutation)
    correct: int  # index of the correct option AS SHOWN: the answer key
    explanation: str | None
    audio_url: str | None = None  # signed (1 h)
    audio_source: Literal["native", "synthetic"] | None = None
    trust: Literal["verified", "pending_review", "ai_generated"]
    origin: Literal["person", "ai_assisted", "ai_generated", "unknown"]
    checked_by: CheckedBy | None = None


class DemoOut(BaseModel):
    item: DemoItem
    lesson: DemoLesson


@router.get("/demo/item", response_model=DemoOut, response_model_exclude_none=True)
def demo_item(
    db: DbSession,
    settings: AppSettings,
    store: Store,
    learner: MaybeLearner,
    lang: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
) -> DemoOut:
    """The sample: a servable choose_meaning item in a core or beta language (or `lang`). Items
    with a clip come first, then core before beta, then course order (unit, lesson and item
    position, then language code). No session needed; nothing is written. With a session, the
    learner's "Native recordings only" applies (M8-03). `404 no_demo_item` when there's none."""
    rows = db.execute(
        select(Item, Lesson, Unit, Language)
        .join(Lesson, Lesson.id == Item.lesson_id)
        .join(Unit, Unit.id == Lesson.unit_id)
        .join(Language, Language.code == Unit.lang)
        .where(
            Item.type == ExerciseType.choose_meaning,
            service.servable_item(settings),
            Language.status.in_(list(AVAILABLE)),
            *([Language.code == lang] if lang else []),
        )
        .order_by(Unit.position, Lesson.position, Item.position, Unit.lang)
    ).all()
    if not rows:
        raise ApiError(404, "no_demo_item", "No sample item is available")
    audio = service.best_audio_by_item(
        db, [r[0].id for r in rows], native_only=hears_native_only(db, learner)
    )
    _, (item, lesson, unit, language) = min(
        enumerate(rows), key=lambda p: (p[1][0].id not in audio, AVAILABLE[p[1][3].status], p[0])
    )
    content = service.ItemContent(item.id, item.revision, item.type, item.prompt, item.answer)
    key = service.answer_key(content, settings.session_secret)
    clip = audio.get(item.id)
    return DemoOut(
        item=DemoItem(
            id=item.id,
            revision=item.revision,
            type="choose_meaning",
            text=str(item.prompt.get("text", "")),
            options=service.present_choices(content, settings.session_secret),
            correct=int(key["correct"]),
            explanation=item.explanation,
            audio_url=store.presigned_get_url(clip.storage_key) if clip else None,
            audio_source=clip.source.value if clip else None,
            trust=item.trust.value,  # type: ignore[arg-type]
            origin=item_origins(db, [item.id])[item.id],
            checked_by=checked_by(item.trust, item.reviewed_by, language.code, language.name),
        ),
        lesson=DemoLesson(
            id=lesson.id,
            title=lesson.title,
            unit_title=unit.title,
            lang=language.code,
            lang_name=language.name,
            est_minutes=lesson.est_minutes,
        ),
    )
