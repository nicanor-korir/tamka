"""Product analytics events (M7-03; docs/09 → Product analytics).

First-party, in Postgres (`analytics_events`). The server emits them where it already sees the
action, in the same transaction (a rolled-back request leaves no event):

- `lesson_started`: POST /v1/attempts, the first lesson answer of a run. Lang, unit, lesson.
- `answer_checked`: POST /v1/attempts, every new attempt (never a replay). Lang, unit, lesson,
  item, item type, context (lesson or review), verdict, correct, latency bucket.
- `lesson_completed`: POST /v1/lessons/{id}/complete, once per run. Lang, unit, lesson, length
  bucket, items answered.
- `review_completed`: POST /v1/reviews/complete, once per session. Lang, length bucket, cards
  reviewed.
- `report_sent`: POST /v1/reports. Lang, unit, lesson, item, item type and the reason code.

Each also has the time, the actor key, guest or user, the client (`web`, or `offline_sync` when
the offline queue sends it later) and the device class.

"Started" is the run's first answer, not the lesson fetch: the service worker pre-caches the next
lesson and a reload or a resume fetches it again, so fetches overcount, while a run (the same one
the player resumes within 24 h) has one first answer. It needs no JavaScript in the lesson route.

Who did it is an **actor key**, never an id: HMAC-SHA256(`Settings.analytics_key`,
"<window>|<guest|user>:<id>"), 32 hex characters, where the window is the number of whole
`ANALYTICS_KEY_ROTATION_DAYS` since 1970-01-01 (0 = one window forever). The same learner has the
same key within a window (to count learners and follow a funnel) and an unrelated one in the
next. Without the key the events can't be linked to an account; with it, only by trying every
account id for the current window. No email, account or guest id, IP address or user agent is
stored: `device` is "mobile" or "desktop" from the user agent, which is then dropped. No free
text: a report's details are never copied, only its reason code.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import Depends, Request
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from tamka.auth.session import AppSettings, Learner
from tamka.core.settings import Settings
from tamka.lessons.service import ACCEPTED, RESUME_WINDOW
from tamka.models import (
    AnalyticsEvent,
    Attempt,
    Item,
    Lesson,
    LessonCompletion,
    Unit,
    Verdict,
)

EventName = Literal[
    "lesson_started", "lesson_completed", "answer_checked", "review_completed", "report_sent"
]
Client = Literal["web", "offline_sync"]
Device = Literal["mobile", "desktop"]

_EPOCH_DAY = 86_400
_LANG = re.compile(r"^[A-Za-z0-9-]{1,16}$")
_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_CODE = re.compile(r"^[a-z_]{1,40}$")
_MOBILE = re.compile(r"Mobi|Android|iPhone|iPad|iPod", re.IGNORECASE)


def key_window(rotation_days: int, at: datetime) -> int:
    """Which rotation window `at` falls in (0 when keys never rotate)."""
    if rotation_days <= 0:
        return 0
    return int(at.timestamp()) // (_EPOCH_DAY * rotation_days)


def actor_key(settings: Settings, learner: Learner, at: datetime) -> str:
    """The pseudonymous key of `learner` at `at` (module doc)."""
    window = key_window(settings.analytics_key_rotation_days, at)
    message = f"{window}|{learner.kind}:{learner.id}".encode()
    return hmac.new(settings.analytics_key, message, hashlib.sha256).hexdigest()[:32]


def device_class(user_agent: str | None, mobile_hint: str | None = None) -> Device | None:
    """A coarse device class from the request headers; the headers themselves aren't kept."""
    if mobile_hint is not None and mobile_hint.strip() in ("?1", "?0"):
        return "mobile" if mobile_hint.strip() == "?1" else "desktop"
    if not user_agent:
        return None
    return "mobile" if _MOBILE.search(user_agent) else "desktop"


def answer_bucket(latency_ms: int | None) -> str | None:
    """How long an answer took, coarsely."""
    if latency_ms is None:
        return None
    seconds = latency_ms / 1000
    for bound, label in ((2, "0-2s"), (5, "2-5s"), (10, "5-10s"), (30, "10-30s")):
        if seconds < bound:
            return label
    return "30s+"


def session_bucket(duration_ms: int) -> str:
    """How long a lesson or review session took, coarsely."""
    minutes = duration_ms / 60_000
    for bound, label in ((1, "0-1m"), (3, "1-3m"), (5, "3-5m"), (10, "5-10m"), (20, "10-20m")):
        if minutes < bound:
            return label
    return "20m+"


def _shaped(value: str | None, pattern: re.Pattern[str]) -> str | None:
    """The value if it looks like an id or code, else nothing (the table's CHECKs agree)."""
    return value if value is not None and pattern.match(value) else None


@dataclass(frozen=True)
class ContentRef:
    lang: str | None = None
    unit_id: str | None = None
    lesson_id: str | None = None


def lesson_ref(db: Session, lesson_id: str) -> ContentRef:
    row = db.execute(
        select(Lesson.unit_id, Unit.lang)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(Lesson.id == lesson_id)
    ).first()
    if row is None:
        return ContentRef(lesson_id=lesson_id)
    return ContentRef(lang=row.lang, unit_id=row.unit_id, lesson_id=lesson_id)


def first_answer_of_run(db: Session, learner: Learner, lesson_id: str, attempt_id: int) -> bool:
    """Whether attempt `attempt_id` (just flushed) is the first lesson answer of its run: no
    other lesson answer to this lesson since the learner last completed it, within the resume
    window (the run the player would resume; tamka.lessons.service.unfinished_run)."""
    now = datetime.now(UTC)
    last = db.scalar(
        select(func.max(LessonCompletion.completed_at)).where(
            getattr(LessonCompletion, learner.column) == learner.id,
            LessonCompletion.lesson_id == lesson_id,
        )
    )
    since = now - RESUME_WINDOW
    if last is not None and last > since:
        since = last
    earlier = db.scalar(
        select(
            exists().where(
                getattr(Attempt, learner.column) == learner.id,
                Attempt.item_id == Item.id,
                Item.lesson_id == lesson_id,
                Attempt.context == "lesson",
                Attempt.created_at >= since,
                Attempt.id != attempt_id,
            )
        )
    )
    return not earlier


@dataclass(frozen=True)
class Analytics:
    """Emits events for one request (`AnalyticsDep`). Does nothing when ANALYTICS_ENABLED=false."""

    settings: Settings
    device: Device | None = None

    def emit(
        self,
        db: Session,
        learner: Learner,
        name: EventName,
        *,
        ref: ContentRef | None = None,
        item_id: str | None = None,
        item_type: str | None = None,
        context: Literal["lesson", "review"] | None = None,
        verdict: Verdict | None = None,
        duration_bucket: str | None = None,
        item_count: int | None = None,
        reason: str | None = None,
        client: Client = "web",
        at: datetime | None = None,
    ) -> None:
        if not self.settings.analytics_enabled:
            return
        at = at or datetime.now(UTC)
        ref = ref or ContentRef()
        db.add(
            AnalyticsEvent(
                name=name,
                occurred_at=at,
                actor_key=actor_key(self.settings, learner, at),
                learner_kind=learner.kind,
                client=client,
                device=self.device,
                lang=_shaped(ref.lang, _LANG),
                unit_id=_shaped(ref.unit_id, _ID),
                lesson_id=_shaped(ref.lesson_id, _ID),
                item_id=_shaped(item_id, _ID),
                item_type=_shaped(item_type, _CODE),
                context=context,
                verdict=verdict.value if verdict is not None else None,
                correct=(verdict in ACCEPTED) if verdict is not None else None,
                duration_bucket=duration_bucket,
                item_count=min(max(item_count, 0), 1000) if item_count is not None else None,
                reason=_shaped(reason, _CODE),
            )
        )

    def answer_checked(
        self,
        db: Session,
        learner: Learner,
        item: Item,
        attempt: Attempt,
        *,
        client: Client = "web",
    ) -> None:
        """`answer_checked` for a new attempt, after `lesson_started` if it opens a run."""
        if not self.settings.analytics_enabled:
            return
        ref = lesson_ref(db, item.lesson_id)
        context: Literal["lesson", "review"] = "review" if attempt.context == "review" else "lesson"
        if context == "lesson" and first_answer_of_run(db, learner, item.lesson_id, attempt.id):
            self.emit(db, learner, "lesson_started", ref=ref, client=client)
        self.emit(
            db,
            learner,
            "answer_checked",
            ref=ref,
            item_id=item.id,
            item_type=item.type.value,
            context=context,
            verdict=attempt.verdict,
            duration_bucket=answer_bucket(attempt.latency_ms),
            client=client,
        )


def get_analytics(request: Request, settings: AppSettings) -> Analytics:
    return Analytics(
        settings=settings,
        device=device_class(
            request.headers.get("user-agent"), request.headers.get("sec-ch-ua-mobile")
        ),
    )


AnalyticsDep = Annotated[Analytics, Depends(get_analytics)]
