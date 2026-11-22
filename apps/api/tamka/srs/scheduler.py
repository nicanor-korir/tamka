"""FSRS scheduling (ADR 0003). Ratings follow the M4-01 mapping in docs/02-MVP-PLAN.md:

- incorrect → Again
- almost, or any hint used → Hard
- correct → Good
- correct and fast (under 2 s for choose items, under 5 s for typed items) → Easy
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from fsrs import Card, Rating, Scheduler

from tamka.core.settings import Settings
from tamka.models import ExerciseType, Verdict

EASY_LATENCY_MS: dict[ExerciseType, int] = {
    ExerciseType.choose_meaning: 2000,
    ExerciseType.choose_target: 2000,
    ExerciseType.listen_type: 5000,
}


def get_scheduler(settings: Settings) -> Scheduler:
    return Scheduler(
        desired_retention=settings.fsrs_desired_retention, enable_fuzzing=settings.fsrs_fuzzing
    )


def rating_for(
    verdict: Verdict, item_type: ExerciseType, latency_ms: int | None, hints_used: int
) -> Rating:
    if verdict in (Verdict.incorrect, Verdict.skipped):
        return Rating.Again
    if verdict is Verdict.almost or hints_used > 0:
        return Rating.Hard
    threshold = EASY_LATENCY_MS.get(item_type)
    if threshold is not None and latency_ms is not None and latency_ms < threshold:
        return Rating.Easy
    return Rating.Good


@dataclass(frozen=True)
class Review:
    at: datetime
    rating: Rating


def replay(scheduler: Scheduler, reviews: Iterable[Review], card: Card | None = None) -> Card:
    """Apply reviews in time order to a card (a new card by default) and return the result."""
    current = card if card is not None else Card()
    for review in sorted(reviews, key=lambda r: r.at):
        # fsrs requires UTC; the database returns timestamps in the session time zone.
        current, _ = scheduler.review_card(current, review.rating, review.at.astimezone(UTC))
    return current
