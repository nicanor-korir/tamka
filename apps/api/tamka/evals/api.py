"""Public eval and quality endpoints (docs/05-API.md → Evals; M6-03).

`GET /v1/evals/latest`, `GET /v1/evals/runs/{id}` and `GET /v1/quality` (what the /quality page
shows: the latest run, the KPI tiles, reviewer counts per language, since P3 the AI candidate
word rejection rate per language and, since P6, the public held-out results, the word-knowledge
probe per language and the candidate runs). No auth: this is the
public model-quality page. A metric that isn't measured yet is `null`, never a made-up number.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tamka.core.db import get_session
from tamka.core.errors import ApiError
from tamka.evals.calibration import auto_check_misses, caught_by_auto_checks
from tamka.evals.candidates import candidate_stats
from tamka.evals.probe import candidate_runs, probe_stats
from tamka.models import (
    EvalResult,
    EvalRun,
    Item,
    Language,
    Lesson,
    ModelRoute,
    Report,
    ReviewerLanguage,
    TrustStatus,
    Unit,
    UserRole,
    UserRoleGrant,
)

router = APIRouter(prefix="/v1", tags=["evals"])
DbSession = Annotated[Session, Depends(get_session)]
Split = Literal["smoke", "public-heldout", "clean"]
REPORT_WINDOW = timedelta(days=30)


class RunInfo(BaseModel):
    id: str
    created_at: datetime
    git_sha: str
    git_dirty: bool
    sets_manifest_sha: str


class Result(BaseModel):
    system_id: str
    lang_pair: str
    split: Split
    set: str | None
    task: str
    metric: str
    status: Literal["ok", "unsupported"]
    value: float | None
    n: int
    ci: tuple[float, float] | None
    ref_in_lexicon: float | None


class Route(BaseModel):
    lang: str
    task: str
    system_id: str
    run_id: str | None


class Latest(BaseModel):
    run: RunInfo | None
    results: list[Result]
    routes: list[Route]


class FullRun(BaseModel):
    run: RunInfo
    config: dict[str, Any]
    hardware: dict[str, Any] | None
    timings_s: dict[str, Any] | None
    results: list[Result]


class Kpis(BaseModel):
    verified_items: int
    verified_languages: int
    reported_share_30d: float | None  # share (0 to 1) of verified items reported in 30 days
    reviewer_agreement_kappa: float | None  # not measured yet (needs two raters per item)
    # Share (0 to 1) of bad generated drafts the automatic checks caught before review, from the
    # newest calibration report; None until it is measured on ≥ 50 reviewed drafts.
    auto_check_reject_share: float | None


class ReviewerCount(BaseModel):
    lang: str
    name: str
    lead: int
    regular: int
    verified_items: int  # lesson items in this language that are verified (live)


class MissedReason(BaseModel):
    reason: str  # a reject reason code (tamka.trust.reasons.REASONS)
    drafts: int  # drafts that passed every check that reviewers rejected with this reason
    share: float | None  # of the reviewed drafts that passed every check (0 to 1)
    reviewer_only: bool  # a reason only reviewers can give (agreement/grammar)


class AutoCheckMisses(BaseModel):
    """M8-06: generated drafts that passed every automatic check, as reviewers judged them."""

    report_id: str
    reviewed: int
    rejected: int
    edited: int
    rejected_without_reason: int
    reasons: list[MissedReason]  # most frequent first


class CandidateReason(BaseModel):
    reason: str  # a reject reason code (tamka.trust.reasons.REASONS)
    words: int  # rejected candidate words with this reason
    share: float | None  # of the rejected candidates (0 to 1)


class CandidateRejection(BaseModel):
    """P3: how often reviewers reject or correct AI candidate words (`sources` has
    `ai-candidate`), per language. A corrected word counts against the AI, like an edited
    generated draft (owner decision 2026-11-24). `rejection_rate`, `ci`, `reasons` and
    `rejected_without_reason` are null / empty until `decided` ≥ `min_decided` (50)."""

    lang: str
    name: str
    proposed: int  # every candidate word, any trust
    decided: int  # n: verified + rejected
    pending: int
    verified: int  # accepted + corrected
    accepted: int  # verified as proposed (revision 1)
    rejected: int
    corrected: int  # verified after a reviewer corrected it (revision > 1)
    rejected_or_corrected: int  # rejected + corrected: the "bad" outcomes
    min_decided: int
    rejection_rate: float | None  # rejected_or_corrected / decided (0 to 1)
    ci: tuple[float, float] | None  # 95% Wilson score interval
    reasons: list[CandidateReason]  # most frequent first
    rejected_without_reason: int | None


class HeldoutResult(Result):
    """A public held-out result (P6) with the run it comes from: the newest run that scored this
    system on this pair, so a later run of other systems doesn't hide it."""

    run_id: str
    run_created_at: datetime


class ProbeVerdict(BaseModel):
    verdict: Literal["correct", "partial", "wrong", "abstained"]
    words: int
    share: float | None  # words / n (0 to 1); null until n ≥ min_n
    ci: tuple[float, float] | None  # 95% Wilson score interval; null until n ≥ min_n


class WordProbe(BaseModel):
    """P6: does the model know the verified words? Per language, the newest probe run that probed
    it: the model's English answer for each verified word scored against the gloss."""

    lang: str
    name: str
    run_id: str | None  # null: never probed
    created_at: datetime | None
    model: str | None
    n: int  # verified words probed
    min_n: int  # shares and intervals from this n (20 for now)
    target_n: int  # what min_n will be raised to (100; owner decision 2026-11-24)
    measured: bool
    verdicts: list[ProbeVerdict]  # correct, partial, wrong, abstained (counts always)
    refusals: int  # abstentions that were refusals
    truncated: int  # abstentions that ran out of tokens
    labelled: int  # verdicts set by an owner label


class CandidateRun(BaseModel):
    """P6: one P3 candidate-word run (from the newest probe record): how many words the model
    proposed for one topic. 0 proposed = it abstained from the whole topic."""

    run_id: str
    created_at: datetime | None
    lang: str
    name: str
    topic: str
    model: str | None
    proposed: int
    accepted: int


class Quality(BaseModel):
    latest: Latest
    # Best split shown: clean > public-heldout > smoke, over the latest run and `public_heldout`.
    headline_split: Split | None
    kpis: Kpis
    reviewers: list[ReviewerCount]
    # None until the newest calibration report is measured on ≥ 50 reviewed drafts.
    auto_check_misses: AutoCheckMisses | None = None
    # P3: candidate-word rejection rate per language (sw and kln-nandi always listed).
    candidate_rejection: list[CandidateRejection] = []
    # P6: public held-out results (contamination risk: public data that models may have seen),
    # newest per (system, pair, metric) over every imported run.
    public_heldout: list[HeldoutResult] = []
    # P6: the word-knowledge probe per language (sw and kln-nandi always listed).
    word_probe: list[WordProbe] = []
    # P6: the candidate-word runs (P3) the newest probe record lists.
    candidate_runs: list[CandidateRun] = []


def _run_info(run: EvalRun) -> RunInfo:
    return RunInfo(
        id=run.id,
        created_at=run.created_at,
        git_sha=run.git_sha,
        git_dirty=run.git_dirty,
        sets_manifest_sha=run.sets_manifest_sha,
    )


def _result(r: EvalResult) -> dict[str, Any]:
    return {
        "system_id": r.system_id,
        "lang_pair": r.lang_pair,
        "split": r.split,
        "set": r.set_name,
        "task": r.task,
        "metric": r.metric,
        "status": r.status,
        "value": r.value,
        "n": r.n,
        "ci": (r.ci_low, r.ci_high) if r.ci_low is not None and r.ci_high is not None else None,
        "ref_in_lexicon": r.ref_in_lexicon,
    }


def _results(db: Session, run_id: str) -> list[Result]:
    rows = db.scalars(
        select(EvalResult)
        .where(EvalResult.run_id == run_id)
        .order_by(EvalResult.lang_pair, EvalResult.split, EvalResult.system_id, EvalResult.metric)
    )
    return [Result.model_validate(_result(r)) for r in rows]


def public_heldout(db: Session) -> list[HeldoutResult]:
    """P6: every public held-out result, newest per (system, pair, task, metric) across runs."""
    rows = db.execute(
        select(EvalResult, EvalRun.created_at)
        .join(EvalRun, EvalRun.id == EvalResult.run_id)
        .where(EvalResult.split == "public-heldout")
        .order_by(EvalRun.created_at.desc(), EvalRun.id.desc())
    ).all()
    newest: dict[tuple[str, str, str, str], HeldoutResult] = {}
    for r, created in rows:
        key = (r.system_id, r.lang_pair, r.task, r.metric)
        if key not in newest:
            newest[key] = HeldoutResult.model_validate(
                _result(r) | {"run_id": r.run_id, "run_created_at": created}
            )
    return sorted(newest.values(), key=lambda x: (x.lang_pair, x.system_id, x.metric))


def latest(db: Session) -> Latest:
    run = db.scalars(select(EvalRun).order_by(EvalRun.created_at.desc()).limit(1)).first()
    routes = [
        Route(lang=r.lang, task=r.task, system_id=r.system_id, run_id=r.run_id)
        for r in db.scalars(select(ModelRoute).order_by(ModelRoute.lang, ModelRoute.task))
    ]
    if run is None:
        return Latest(run=None, results=[], routes=routes)
    return Latest(run=_run_info(run), results=_results(db, run.id), routes=routes)


@router.get("/evals/latest", response_model=Latest)
def evals_latest(db: DbSession) -> Latest:
    return latest(db)


@router.get("/evals/runs/{run_id}", response_model=FullRun)
def evals_run(run_id: str, db: DbSession) -> FullRun:
    run = db.get(EvalRun, run_id)
    if run is None:
        raise ApiError(404, "run_not_found", f"Eval run {run_id} does not exist")
    return FullRun(
        run=_run_info(run),
        config=run.config,
        hardware=run.hardware,
        timings_s=run.timings_s,
        results=_results(db, run.id),
    )


def kpis(db: Session, now: datetime | None = None) -> Kpis:
    verified = (
        select(Item.id, Unit.lang)
        .join(Lesson, Lesson.id == Item.lesson_id)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(Item.trust == TrustStatus.verified)
        .subquery()
    )
    total = db.scalar(select(func.count()).select_from(verified)) or 0
    langs = db.scalar(select(func.count(func.distinct(verified.c.lang)))) or 0
    since = (now or datetime.now(UTC)) - REPORT_WINDOW
    reported = (
        db.scalar(
            select(func.count(func.distinct(Report.item_id))).where(
                Report.item_id.in_(select(verified.c.id)), Report.created_at >= since
            )
        )
        or 0
    )
    return Kpis(
        verified_items=total,
        verified_languages=langs,
        reported_share_30d=round(reported / total, 4) if total else None,
        reviewer_agreement_kappa=None,
        auto_check_reject_share=caught_by_auto_checks(db),
    )


def reviewer_counts(db: Session) -> list[ReviewerCount]:
    """Distinct reviewers per language, split into leads and regular reviewers, next to the
    language's verified lesson items. Counts only."""
    rows = db.execute(
        select(
            ReviewerLanguage.lang,
            ReviewerLanguage.user_id,
            func.bool_or(ReviewerLanguage.is_lead),
        )
        .join(
            UserRoleGrant,
            (UserRoleGrant.user_id == ReviewerLanguage.user_id)
            & (UserRoleGrant.role == UserRole.reviewer),
        )
        .group_by(ReviewerLanguage.lang, ReviewerLanguage.user_id)
    ).all()
    counts: dict[str, list[int]] = {}
    for lang, _user, is_lead in rows:
        c = counts.setdefault(lang, [0, 0])
        c[0 if is_lead else 1] += 1
    verified: dict[str, int] = dict(
        db.execute(
            select(Unit.lang, func.count(Item.id))
            .join(Lesson, Lesson.unit_id == Unit.id)
            .join(Item, Item.lesson_id == Lesson.id)
            .where(Item.trust == TrustStatus.verified)
            .group_by(Unit.lang)
        ).all()
    )
    return [
        ReviewerCount(
            lang=language.code,
            name=language.name,
            lead=counts.get(language.code, [0, 0])[0],
            regular=counts.get(language.code, [0, 0])[1],
            verified_items=verified.get(language.code, 0),
        )
        for language in db.scalars(select(Language).order_by(Language.code))
    ]


@router.get("/quality", response_model=Quality)
def quality(db: DbSession) -> Quality:
    data = latest(db)
    heldout = public_heldout(db)
    splits = {r.split for r in data.results} | {r.split for r in heldout}
    order: tuple[Split, ...] = ("clean", "public-heldout", "smoke")
    headline = next((s for s in order if s in splits), None)
    return Quality(
        latest=data,
        headline_split=headline,
        kpis=kpis(db),
        reviewers=reviewer_counts(db),
        auto_check_misses=_misses(db),
        candidate_rejection=[
            CandidateRejection.model_validate(s.as_dict()) for s in candidate_stats(db)
        ],
        public_heldout=heldout,
        word_probe=[WordProbe.model_validate(s.as_dict()) for s in probe_stats(db)],
        candidate_runs=[CandidateRun.model_validate(r) for r in candidate_runs(db)],
    )


def _misses(db: Session) -> AutoCheckMisses | None:
    data = auto_check_misses(db)
    return AutoCheckMisses.model_validate(data) if data is not None else None
