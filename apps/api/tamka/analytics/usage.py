"""The usage dashboard (M7-03): GET /v1/admin/usage, shown on /admin/usage.

Product numbers come from the named queries in `queries.sql` (the documented dashboard queries,
run as they are); request numbers from this API process's in-memory metrics
(`tamka.observability.metrics`). Also the retention purge (python -m tamka.admin purge-analytics).
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from tamka.core.settings import Settings
from tamka.models import AnalyticsEvent, ErrorEvent, Language
from tamka.observability.metrics import REGISTRY, SAMPLES, Metrics

QUERIES_FILE = Path(__file__).with_name("queries.sql")
TOP_LESSONS = 20
RETENTION = timedelta(days=400)  # about 13 months (docs/09)
ERROR_RETENTION = timedelta(days=30)
_NAME = re.compile(r"^-- name: (\w+)\s*$", re.MULTILINE)


@cache
def queries() -> dict[str, str]:
    """The named queries of queries.sql, comment lines removed."""
    source = QUERIES_FILE.read_text(encoding="utf-8")
    parts = _NAME.split(source)
    out: dict[str, str] = {}
    for name, body in zip(parts[1::2], parts[2::2], strict=True):
        sql = "\n".join(
            line for line in body.splitlines() if not line.lstrip().startswith("--")
        ).strip()
        out[name] = sql.rstrip(";")
    return out


def run(db: Session, name: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(row._mapping) for row in db.execute(text(queries()[name]), params)]


# ───────────── response ─────────────


class UsageTotals(BaseModel):
    lessons_started: int
    lessons_completed: int
    completion_rate: float | None
    answers: int
    correct: int
    accuracy: float | None
    review_sessions: int
    cards_reviewed: int
    reports: int
    reports_per_100_lessons: float | None
    learners: int


class DayUsage(BaseModel):
    day: date
    started: int
    completed: int
    completion_rate: float | None


class LanguageUsage(BaseModel):
    lang: str
    name: str
    lessons_started: int
    lessons_completed: int
    completion_rate: float | None
    answers: int
    accuracy: float | None
    review_sessions: int
    cards_reviewed: int
    reports: int
    reports_per_100_lessons: float | None


class LessonUsage(BaseModel):
    lesson_id: str
    title: str | None
    lang: str | None
    started: int
    completed: int
    completion_rate: float | None


class ItemTypeUsage(BaseModel):
    item_type: str | None
    context: str | None
    answers: int
    correct: int
    accuracy: float | None


class RouteMetrics(BaseModel):
    method: str
    route: str
    requests: int
    errors_4xx: int
    errors_5xx: int
    p50_ms: float | None
    p95_ms: float | None
    samples: int


class RequestMetrics(BaseModel):
    """This API process's numbers since it started (one of the API's workers)."""

    since: datetime
    sample_size: int
    routes: list[RouteMetrics]


class Usage(BaseModel):
    window_days: int
    since: datetime
    until: datetime
    analytics_enabled: bool
    key_rotation_days: int
    totals: UsageTotals
    by_day: list[DayUsage]
    by_language: list[LanguageUsage]
    by_lesson: list[LessonUsage]
    by_item_type: list[ItemTypeUsage]
    requests: RequestMetrics


def rate(part: int, whole: int, digits: int = 4) -> float | None:
    return round(part / whole, digits) if whole else None


def _f(value: Any) -> float | None:
    return float(value) if value is not None else None


def usage(
    db: Session,
    settings: Settings,
    *,
    days: int,
    now: datetime | None = None,
    metrics: Metrics = REGISTRY,
) -> Usage:
    until = now or datetime.now(UTC)
    since = until - timedelta(days=days)
    window = {"since": since, "until": until}

    lang_days = run(db, "lesson_completion_by_lang_day", **window)
    lessons = run(db, "lesson_completion_by_lesson", **window, limit=TOP_LESSONS)
    item_types = run(db, "answer_accuracy_by_item_type", **window)
    answers = {r["lang"]: r for r in run(db, "answer_accuracy_by_lang", **window)}
    reviews = {r["lang"]: r for r in run(db, "review_completion_by_lang", **window)}
    reports = {r["lang"]: r for r in run(db, "reports_per_100_lessons_by_lang", **window)}
    learners = int(run(db, "learners", **window)[0]["learners"])

    # Lessons per UTC day (every day of the window, all languages) and per language.
    per_day: dict[date, list[int]] = {}
    per_lang: dict[str | None, list[int]] = {}
    for r in lang_days:
        for bucket in (
            per_day.setdefault(r["day"], [0, 0]),
            per_lang.setdefault(r["lang"], [0, 0]),
        ):
            bucket[0] += r["started"]
            bucket[1] += r["completed"]
    first = since.astimezone(UTC).date()
    by_day = []
    for i in range((until.astimezone(UTC).date() - first).days + 1):
        d = first + timedelta(days=i)
        started, completed = per_day.get(d, [0, 0])
        by_day.append(
            DayUsage(
                day=d,
                started=started,
                completed=completed,
                completion_rate=rate(completed, started),
            )
        )

    names = dict(db.execute(select(Language.code, Language.name)).tuples().all())
    langs = sorted(
        {code for code in (*per_lang, *answers, *reviews, *reports) if code is not None},
        key=lambda code: names.get(code, code),
    )
    by_language = []
    for code in langs:
        started, completed = per_lang.get(code, [0, 0])
        a, rv, rp = answers.get(code, {}), reviews.get(code, {}), reports.get(code, {})
        n_reports = int(rp.get("reports", 0))
        by_language.append(
            LanguageUsage(
                lang=code,
                name=names.get(code, code),
                lessons_started=started,
                lessons_completed=completed,
                completion_rate=rate(completed, started),
                answers=int(a.get("answers", 0)),
                accuracy=_f(a.get("accuracy")),
                review_sessions=int(rv.get("sessions", 0)),
                cards_reviewed=int(rv.get("cards_reviewed", 0)),
                reports=n_reports,
                reports_per_100_lessons=_f(rp.get("reports_per_100_lessons")),
            )
        )

    t_started = sum(v[0] for v in per_lang.values())
    t_completed = sum(v[1] for v in per_lang.values())
    t_answers = sum(int(r["answers"]) for r in answers.values())
    t_correct = sum(int(r["correct"]) for r in answers.values())
    t_reports = sum(int(r["reports"]) for r in reports.values())
    totals = UsageTotals(
        lessons_started=t_started,
        lessons_completed=t_completed,
        completion_rate=rate(t_completed, t_started),
        answers=t_answers,
        correct=t_correct,
        accuracy=rate(t_correct, t_answers),
        review_sessions=sum(int(r["sessions"]) for r in reviews.values()),
        cards_reviewed=sum(int(r["cards_reviewed"]) for r in reviews.values()),
        reports=t_reports,
        reports_per_100_lessons=(round(100 * t_reports / t_completed, 2) if t_completed else None),
        learners=learners,
    )

    return Usage(
        window_days=days,
        since=since,
        until=until,
        analytics_enabled=settings.analytics_enabled,
        key_rotation_days=settings.analytics_key_rotation_days,
        totals=totals,
        by_day=by_day,
        by_language=by_language,
        by_lesson=[
            LessonUsage(
                lesson_id=r["lesson_id"],
                title=r["title"],
                lang=r["lang"],
                started=int(r["started"]),
                completed=int(r["completed"]),
                completion_rate=_f(r["completion_rate"]),
            )
            for r in lessons
        ],
        by_item_type=[
            ItemTypeUsage(
                item_type=r["item_type"],
                context=r["context"],
                answers=int(r["answers"]),
                correct=int(r["correct"]),
                accuracy=_f(r["accuracy"]),
            )
            for r in item_types
        ],
        requests=RequestMetrics(
            since=datetime.fromtimestamp(metrics.started_at, UTC),
            sample_size=SAMPLES,
            routes=[RouteMetrics(**vars(r)) for r in metrics.summary()],
        ),
    )


# ───────────── retention ─────────────


def purge(
    db: Session,
    *,
    older_than: timedelta = RETENTION,
    errors_older_than: timedelta = ERROR_RETENTION,
    now: datetime | None = None,
    dry_run: bool = False,
) -> tuple[int, int]:
    """Delete analytics events older than `older_than` and caught errors older than
    `errors_older_than`. Returns (events, errors) deleted (or that would be, with `dry_run`).
    The caller commits."""
    now = now or datetime.now(UTC)
    events_cut, errors_cut = now - older_than, now - errors_older_than
    if dry_run:
        n_events = db.scalar(select(func.count()).where(AnalyticsEvent.occurred_at < events_cut))
        n_errors = db.scalar(select(func.count()).where(ErrorEvent.created_at < errors_cut))
        return int(n_events or 0), int(n_errors or 0)
    # analytics_events is append-only; its trigger lets this transaction delete (migration 0021).
    db.execute(text("SET LOCAL tamka.purging = 'on'"))
    events = db.execute(
        delete(AnalyticsEvent)
        .where(AnalyticsEvent.occurred_at < events_cut)
        .returning(AnalyticsEvent.id)
    ).all()
    errors = db.execute(
        delete(ErrorEvent).where(ErrorEvent.created_at < errors_cut).returning(ErrorEvent.id)
    ).all()
    return len(events), len(errors)
