"""`python -m tamka.admin backfill-content-approvals` (owner, 2026-11-25): words the owner verified
by editing content/ get a review trail (a lead grant and one approval each), and nothing about the
words changes. The fixture's five Nandi words are verified and signed `owner`, as the real ones
are."""

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, any_, create_engine, func, select
from sqlalchemy.orm import Session

from tamka.admin.__main__ import main
from tamka.auth.grants import find_or_create_user, grant_reviewer
from tamka.models import (
    DecisionKind,
    Lexeme,
    ReviewDecision,
    ReviewerLanguage,
    ReviewTask,
    RoleEvent,
    TrustStatus,
)
from tamka.trust.backfill import NOTE, BackfillError, backfill_content_approvals
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database

pytestmark = pytest.mark.usefixtures("require_db")

EMAIL = "lead@example.com"  # test data, not a real address
AT = datetime(2026, 11, 25, 6, 9, 39, tzinfo=UTC)


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_backfill_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_backfill", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def owner_words(db: Session, lang: str = "kln-nandi") -> list[Lexeme]:
    return list(
        db.scalars(
            select(Lexeme)
            .where(
                Lexeme.lang == lang,
                Lexeme.trust == TrustStatus.verified,
                any_(Lexeme.reviewed_by) == "owner",
            )
            .order_by(Lexeme.id)
        )
    )


def snapshot(db: Session) -> dict[str, tuple[object, ...]]:
    return {
        lx.id: (lx.trust, list(lx.reviewed_by), lx.revision, lx.text, lx.gloss_en, lx.content_hash)
        for lx in db.scalars(select(Lexeme))
    }


def test_grants_lead_and_records_one_approval_per_owner_word(db: Session) -> None:
    words = owner_words(db)
    assert len(words) >= 5
    before = snapshot(db)
    report = backfill_content_approvals(db, EMAIL, "kln-nandi", at=AT, commit="513d546")
    db.commit()

    assert report.lead_granted and report.account_created
    assert report.backfilled == [w.id for w in words] and report.already == []
    user = find_or_create_user(db, EMAIL)
    lead = db.scalars(
        select(ReviewerLanguage).where(
            ReviewerLanguage.user_id == user.id, ReviewerLanguage.lang == "kln-nandi"
        )
    ).one()
    assert lead.is_lead and lead.dialect == "nandi"
    events = db.scalars(select(RoleEvent).where(RoleEvent.user_id == user.id)).all()
    assert [(e.event, e.role, e.lang, e.actor_id) for e in events] == [
        ("granted", "lead", "kln-nandi", None)
    ]
    for word in words:
        rows = db.execute(
            select(ReviewDecision, ReviewTask)
            .join(ReviewTask, ReviewTask.id == ReviewDecision.task_id)
            .where(ReviewTask.lexeme_id == word.id)
        ).all()
        assert len(rows) == 1, word.id
        decision, task = rows[0]
        assert decision.reviewer_id == user.id and decision.decision is DecisionKind.approve
        assert decision.item_revision == word.revision and decision.created_at == AT
        assert decision.correction == {"note": NOTE, "content_commit": "513d546"}
        assert task.status == "resolved" and task.lang == "kln-nandi"
    # Never a change to a word: trust, signature, revision, text and hash stay as they were.
    assert snapshot(db) == before
    # Only the owner's words of that language.
    assert not db.scalar(
        select(func.count())
        .select_from(ReviewDecision)
        .join(ReviewTask, ReviewTask.id == ReviewDecision.task_id)
        .where(ReviewTask.lang != "kln-nandi")
    )


def test_running_it_again_changes_nothing(db: Session) -> None:
    backfill_content_approvals(db, EMAIL, "kln-nandi", at=AT)
    db.commit()
    count = db.scalar(select(func.count()).select_from(ReviewDecision))
    again = backfill_content_approvals(db, EMAIL, "kln-nandi", at=AT)
    db.commit()
    assert not again.lead_granted and not again.account_created and again.backfilled == []
    assert again.already == [w.id for w in owner_words(db)]
    assert db.scalar(select(func.count()).select_from(ReviewDecision)) == count
    assert db.scalar(select(func.count()).select_from(RoleEvent)) == 1


def test_an_existing_lead_keeps_their_grant_and_no_event_is_logged(db: Session) -> None:
    user = find_or_create_user(db, EMAIL)
    grant_reviewer(db, user, "kln-nandi", "nandi", lead=True)
    db.commit()
    report = backfill_content_approvals(db, EMAIL, "kln-nandi", at=AT)
    assert not report.lead_granted and report.backfilled
    assert db.scalar(select(func.count()).select_from(RoleEvent)) == 0


def test_dry_run_writes_nothing_and_unknown_language_is_refused(
    db: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("tamka.admin.__main__.get_engine", lambda: engine)
    argv = ["backfill-content-approvals", "--email", EMAIL, "--lang", "kln-nandi"]
    assert main([*argv, "--dry-run", "--at", "2026-11-25T06:09:39Z"]) == 0
    out = capsys.readouterr().out
    assert "would grant lead for kln-nandi" in out and "dry run, nothing written" in out
    assert db.scalar(select(func.count()).select_from(ReviewDecision)) == 0
    assert db.scalar(select(func.count()).select_from(RoleEvent)) == 0
    with pytest.raises(BackfillError):
        backfill_content_approvals(db, EMAIL, "xx", at=AT)
    assert main([*argv, "--at", "2026-11-25T06:09:39Z", "--commit", "513d546"]) == 0
    assert f"{len(owner_words(db))} recorded" in capsys.readouterr().out
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(ReviewDecision)) == len(owner_words(db))
