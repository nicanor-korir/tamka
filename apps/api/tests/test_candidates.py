"""P3: AI candidate words in the trust loop and on /quality.

Candidate words (`python -m tamka_ml.candidates`) are `pending_review` lexemes with
`sources: ["ai-candidate"]` and a `provenance`; Nandi ones carry `needs_lead`. Placeholder strings
in brackets are test data, not language content.
"""

import json
import shutil
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from tamka.content.export import export_content
from tamka.content.load import LEXEME_CONTENT_FIELDS, content_hash, load_content
from tamka.evals.candidates import MIN_DECIDED, wilson
from tamka.models import (
    DecisionKind,
    Lexeme,
    ReviewDecision,
    ReviewTask,
    TaskKind,
    TrustStatus,
    User,
)
from tamka.trust.api import DecisionIn, ReportIn
from tamka.trust.lexemes import open_lexeme_task
from tamka.trust.provenance import lexeme_origin
from tamka.trust.reasons import REASONS, REPORT_REASONS, WORD_CARD_REASONS, WORD_REASONS
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.test_lexeme_review import as_user, decide, learner

RUN_ID = "2026-11-24T1200Z-abc123"


def provenance(**extra: Any) -> dict[str, Any]:
    return {
        "source": "ai-candidate",
        "model": "claude-haiku-5-5",
        "prompt_template_sha256": "0" * 64,
        "topic": "greetings",
        "run_id": RUN_ID,
        "confidence": 0.8,
        "created": "2026-11-24",
        **extra,
    }


SW_CANDIDATE: dict[str, Any] = {
    "id": "sw.placeholder_one",
    "lang": "sw",
    "text": "[placeholder one]",
    "gloss_en": "a placeholder",
    "pos": "interjection",
    "dialect": "standard",
    "register": "neutral",
    "trust": "pending_review",
    "sources": ["ai-candidate"],
    "notes": "AI candidate (test).",
    "provenance": provenance(),
}
NANDI_CANDIDATE: dict[str, Any] = {
    **SW_CANDIDATE,
    "id": "kln-nandi.placeholder_two",
    "lang": "kln-nandi",
    "text": "[placeholder two]",
    "dialect": "nandi",
    "provenance": provenance(needs_lead=True),
}


# ───────────── no database ─────────────


def test_word_reasons_are_for_reviewers_only() -> None:
    assert set(WORD_REASONS) <= set(REASONS)
    assert not set(WORD_REASONS) & set(REPORT_REASONS)
    # The owner's five: made-up word, wrong meaning, wrong dialect, other language, spelling.
    assert WORD_CARD_REASONS[:5] == (
        "made_up_word",
        "wrong_meaning",
        "wrong_dialect",
        "other_language_leak",
        "spelling",
    )
    assert set(WORD_CARD_REASONS) <= set(REASONS)
    body = DecisionIn(decision="reject", reasons=list(WORD_REASONS))
    assert body.reasons == list(WORD_REASONS)
    with pytest.raises(ValueError, match="reason must be one of"):
        ReportIn(item_id="sw.u01.l01.i01", reason="made_up_word")


def test_candidate_words_are_ai_generated() -> None:
    assert lexeme_origin(["ai-candidate"]) == "ai_generated"


@pytest.mark.parametrize(
    ("k", "n", "low", "high"),
    [(10, 50, 0.1124, 0.3304), (0, 50, 0.0, 0.0713), (50, 50, 0.9287, 1.0), (1, 2, 0.0945, 0.9055)],
)
def test_wilson_interval(k: int, n: int, low: float, high: float) -> None:
    lo, hi = wilson(k, n)
    assert (round(lo, 4), round(hi, 4)) == (low, high)
    with pytest.raises(ValueError):
        wilson(0, 0)


# ───────────── database ─────────────

db_only = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_candidates_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_candidates", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def content_with_candidates(tmp_path: Path) -> Path:
    root = tmp_path / "content"
    shutil.copytree(
        FIXTURE_CONTENT, root, ignore=shutil.ignore_patterns("package.json", ".DS_Store")
    )
    for row in (SW_CANDIDATE, NANDI_CANDIDATE):
        path = root / "lexicon" / f"{row['lang']}.jsonl"
        text = path.read_text(encoding="utf-8")
        sep = "" if text.endswith("\n") or not text else "\n"
        path.write_text(text + sep + json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    return root


def task_of(db: Session, lexeme_id: str) -> str:
    task = open_lexeme_task(db, lexeme_id)
    assert task is not None
    return str(task.id)


@db_only
def test_a_batch_lands_as_pending_word_tasks_with_provenance(
    engine: Engine, db: Session, tmp_path: Path
) -> None:
    root = content_with_candidates(tmp_path)
    report = load_content(db, root)
    db.commit()
    assert {SW_CANDIDATE["id"], NANDI_CANDIDATE["id"]} <= set(report.tasks_opened)
    lexeme = db.get(Lexeme, SW_CANDIDATE["id"])
    assert lexeme is not None and lexeme.trust is TrustStatus.pending_review
    assert lexeme.provenance == SW_CANDIDATE["provenance"]
    # Provenance is not content: the hash covers the authored fields only.
    assert lexeme.content_hash == content_hash(SW_CANDIDATE, LEXEME_CONTENT_FIELDS)

    r = as_user(engine, db, "sw@example.com", "sw")
    summary = next(
        t
        for t in r.get("/v1/reviewer/queue", params={"kind": "lexeme", "limit": 100}).json()[
            "tasks"
        ]
        if t["lexeme_id"] == SW_CANDIDATE["id"]
    )
    assert (summary["kind"], summary["origin"], summary["approvals_needed"]) == (
        "lexeme",
        "ai_generated",
        2,
    )
    detail = r.get(f"/v1/reviewer/tasks/{summary['id']}").json()
    assert detail["provenance"]["run_id"] == RUN_ID
    assert detail["provenance"]["model"] == "claude-haiku-5-5"
    assert detail["lexeme"]["needs_lead"] is False
    assert detail["lexeme"]["sources"] == ["ai-candidate"]

    # Learners never see it (rule 1): the lexicon search hides pending words.
    words = learner(engine).get("/v1/lexicon", params={"q": "placeholder"}).json()["items"]
    assert SW_CANDIDATE["id"] not in {w["id"] for w in words}

    # Loading the same tree again changes nothing (provenance included).
    again = load_content(db, root)
    db.commit()
    assert again.changed == 0, again.summary()


@db_only
def test_a_nandi_candidate_needs_a_lead(engine: Engine, db: Session, tmp_path: Path) -> None:
    load_content(db, content_with_candidates(tmp_path))
    db.commit()
    task_id = task_of(db, NANDI_CANDIDATE["id"])
    a = as_user(engine, db, "a@example.com", "kln-nandi/nandi")
    b = as_user(engine, db, "b@example.com", "kln-nandi/nandi")
    detail = a.get(f"/v1/reviewer/tasks/{task_id}").json()
    assert detail["lexeme"]["needs_lead"] is True
    decide(a, task_id, "approve", dialect="nandi")
    two = decide(b, task_id, "approve", dialect="nandi").json()
    # Two regular approvals reach the count, but no lead approved: still pending.
    assert (two["approvals"], two["item_trust"], two["task_status"]) == (
        2,
        "pending_review",
        "open",
    )
    lead = as_user(engine, db, "lead@example.com", "kln-nandi/nandi", lead=True)
    done = decide(lead, task_id, "approve", dialect="nandi").json()
    assert (done["item_trust"], done["task_status"]) == ("verified", "resolved")


@db_only
def test_a_lead_alone_verifies_a_nandi_candidate(
    engine: Engine, db: Session, tmp_path: Path
) -> None:
    load_content(db, content_with_candidates(tmp_path))
    db.commit()
    lead = as_user(engine, db, "lead@example.com", "kln-nandi/nandi", lead=True)
    res = decide(lead, task_of(db, NANDI_CANDIDATE["id"]), "approve", dialect="nandi").json()
    assert res["item_trust"] == "verified"


@db_only
def test_a_reviewer_rejects_a_made_up_word_and_export_keeps_provenance(
    engine: Engine, db: Session, tmp_path: Path
) -> None:
    root = content_with_candidates(tmp_path)
    load_content(db, root)
    db.commit()
    r = as_user(engine, db, "sw@example.com", "sw")
    res = decide(
        r, task_of(db, SW_CANDIDATE["id"]), "reject", reasons=["made_up_word", "spelling"]
    ).json()
    assert (res["item_trust"], res["task_status"]) == ("rejected", "resolved")

    db.expire_all()
    out = export_content(db, root)
    assert SW_CANDIDATE["id"] in out.lexemes
    lines = (root / "lexicon" / "sw.jsonl").read_text(encoding="utf-8").splitlines()
    entry = next(json.loads(x) for x in lines if SW_CANDIDATE["id"] in x)
    assert entry["trust"] == "rejected" and entry["provenance"] == SW_CANDIDATE["provenance"]
    again = load_content(db, root)
    db.commit()
    assert again.changed == 0, again.summary()


def add_candidates(
    db: Session,
    lang: str,
    verified: int,
    rejected: list[list[str]],
    corrected: int = 0,
    other: Sequence[tuple[TrustStatus, int]] = (),
) -> None:
    """`verified` candidates verified as proposed (revision 1), `corrected` verified after a
    correction (revision 2), one rejected candidate per reasons list (each with a reject decision
    by one reviewer), then `other` (trust, revision) rows without decisions."""
    reviewer = User(email=f"stats-{lang}@example.com")
    db.add(reviewer)
    db.flush()
    rows: list[tuple[TrustStatus, list[str] | None, int]] = [
        (TrustStatus.verified, None, 1)
    ] * verified
    rows += [(TrustStatus.verified, None, 2)] * corrected
    rows += [(TrustStatus.rejected, reasons, 1) for reasons in rejected]
    rows += [(trust, None, revision) for trust, revision in other]
    for n, (trust, reasons, revision) in enumerate(rows):
        lid = f"{lang}.cand_{n}"
        entry = {"text": f"[candidate {n}]", "gloss_en": "a placeholder"}
        db.add(
            Lexeme(
                id=lid,
                lang=lang,
                text=entry["text"],
                text_folded=entry["text"],
                gloss_en=entry["gloss_en"],
                dialect="nandi" if lang == "kln-nandi" else None,
                trust=trust,
                revision=revision,
                content_hash=content_hash(entry, LEXEME_CONTENT_FIELDS),
                sources=["ai-candidate"],
                reviewed_by=["user:x"] if trust is TrustStatus.verified else [],
                provenance=provenance(),
            )
        )
        db.flush()
        if reasons is not None:
            task = ReviewTask(kind=TaskKind.lexeme, lexeme_id=lid, lang=lang, status="resolved")
            db.add(task)
            db.flush()
            db.add(
                ReviewDecision(
                    task_id=task.id,
                    reviewer_id=reviewer.id,
                    decision=DecisionKind.reject,
                    reasons=reasons,
                    item_revision=1,
                )
            )
    db.commit()


def candidate_rows(c: TestClient) -> dict[str, dict[str, Any]]:
    return {r["lang"]: r for r in c.get("/v1/quality").json()["candidate_rejection"]}


@db_only
def test_quality_shows_the_rejection_rate_only_from_50_decided(engine: Engine, db: Session) -> None:
    rows = candidate_rows(learner(engine))
    assert list(rows) == ["sw", "kln-nandi"]  # always listed, even with no candidates
    assert rows["sw"]["decided"] == 0 and rows["sw"]["rejection_rate"] is None

    # 49 decided: not measured yet.
    add_candidates(db, "sw", 39, [["made_up_word"]] * 10)
    sw = candidate_rows(learner(engine))["sw"]
    assert (sw["decided"], sw["rejected"], sw["min_decided"]) == (49, 10, MIN_DECIDED)
    assert sw["rejection_rate"] is None and sw["ci"] is None and sw["reasons"] == []

    # The 50th decision: measured, with n and a 95% Wilson interval.
    lid = "sw.cand_extra"
    entry = {"text": "[candidate extra]", "gloss_en": "a placeholder"}
    db.add(
        Lexeme(
            id=lid,
            lang="sw",
            text=entry["text"],
            text_folded=entry["text"],
            gloss_en=entry["gloss_en"],
            trust=TrustStatus.rejected,
            content_hash=content_hash(entry, LEXEME_CONTENT_FIELDS),
            sources=["ai-candidate"],
            provenance=provenance(),
        )
    )
    # A pending candidate doesn't count; a hand-written rejected word doesn't either.
    db.add(
        Lexeme(
            id="sw.cand_pending",
            lang="sw",
            text="[candidate pending]",
            text_folded="[candidate pending]",
            gloss_en="a placeholder",
            trust=TrustStatus.pending_review,
            content_hash="h",
            sources=["ai-candidate"],
            provenance=provenance(),
        )
    )
    db.commit()
    sw = candidate_rows(learner(engine))["sw"]
    assert (sw["decided"], sw["rejected"], sw["verified"], sw["pending"]) == (50, 11, 39, 1)
    assert (sw["accepted"], sw["corrected"], sw["rejected_or_corrected"]) == (39, 0, 11)
    assert sw["rejection_rate"] == 0.22
    low, high = wilson(11, 50)
    assert sw["ci"] == [round(low, 4), round(high, 4)]
    assert sw["reasons"] == [{"reason": "made_up_word", "words": 10, "share": 0.9091}]
    assert sw["rejected_without_reason"] == 1  # the extra one has no reject decision
    assert candidate_rows(learner(engine))["kln-nandi"]["rejection_rate"] is None


@db_only
def test_quality_counts_each_reason_once_per_word(engine: Engine, db: Session) -> None:
    add_candidates(
        db,
        "kln-nandi",
        40,
        [["made_up_word", "spelling"]] * 4 + [["wrong_meaning"]] * 5 + [["wrong_dialect"]],
    )
    row = candidate_rows(learner(engine))["kln-nandi"]
    assert (row["decided"], row["rejected"], row["rejection_rate"]) == (50, 10, 0.2)
    assert row["reasons"] == [
        {"reason": "wrong_meaning", "words": 5, "share": 0.5},
        {"reason": "made_up_word", "words": 4, "share": 0.4},
        {"reason": "spelling", "words": 4, "share": 0.4},
        {"reason": "wrong_dialect", "words": 1, "share": 0.1},
    ]
    assert row["rejected_without_reason"] == 0
    # Not a candidate: the owner's words never count.
    assert db.scalar(select(Lexeme.id).where(Lexeme.id == "kln-nandi.chamgei")) is not None


@db_only
def test_quality_counts_a_corrected_word_as_bad(engine: Engine, db: Session) -> None:
    """Owner decision 2026-11-24: a word a reviewer had to correct before verifying it counts
    against the AI (rate = (rejected + corrected) / decided), like an edited generated draft."""
    add_candidates(
        db,
        "sw",
        30,
        [["made_up_word"]] * 6 + [["wrong_meaning"]] * 4,
        corrected=10,
        # Corrected and back in review, or corrected then rejected: not "corrected".
        other=[(TrustStatus.pending_review, 2), (TrustStatus.rejected, 2)],
    )
    sw = candidate_rows(learner(engine))["sw"]
    assert (sw["proposed"], sw["decided"], sw["pending"]) == (52, 51, 1)
    assert (sw["verified"], sw["accepted"], sw["corrected"]) == (40, 30, 10)
    assert (sw["rejected"], sw["rejected_or_corrected"]) == (11, 21)
    assert sw["rejection_rate"] == round(21 / 51, 4)
    low, high = wilson(21, 51)
    assert sw["ci"] == [round(low, 4), round(high, 4)]
    # Reasons stay about the rejected words only.
    assert sw["reasons"] == [
        {"reason": "made_up_word", "words": 6, "share": round(6 / 11, 4)},
        {"reason": "wrong_meaning", "words": 4, "share": round(4 / 11, 4)},
    ]
    assert sw["rejected_without_reason"] == 1


@db_only
def test_quality_corrections_count_below_50_but_give_no_rate(engine: Engine, db: Session) -> None:
    add_candidates(db, "kln-nandi", 20, [["spelling"]] * 4, corrected=25)
    row = candidate_rows(learner(engine))["kln-nandi"]
    assert (row["decided"], row["corrected"], row["rejected_or_corrected"]) == (49, 25, 29)
    assert row["rejection_rate"] is None and row["ci"] is None and row["reasons"] == []
