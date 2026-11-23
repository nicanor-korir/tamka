"""Owner trust audit (2026-11-23): withdraw a non-native reviewer's approvals via decisions."""

import json
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.orm import Session

from tamka.admin.__main__ import grant
from tamka.content.export import export_content
from tamka.content.load import load_content
from tamka.models import (
    DecisionKind,
    Item,
    Lesson,
    Lexeme,
    ReviewDecision,
    ReviewTask,
    TrustStatus,
    Unit,
)
from tamka.trust.revoke import RevokeError, main, revoke
from tamka.trust.service import DecisionError, decide
from tests.dbutil import loaded_template, scratch_database
from tests.test_trust import CONTENT, client

pytestmark = pytest.mark.usefixtures("require_db")
REASON = "approver is not a native Gĩkũyũ speaker"


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_revoke_tpl", CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_revoke", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        grant(session, "owner@example.com", "reviewer", "sw", "standard")
        session.commit()
        yield session


def verified(db: Session, lang: str) -> tuple[int, int]:
    items = db.scalar(
        select(func.count())
        .select_from(Item)
        .join(Lesson, Lesson.id == Item.lesson_id)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(Unit.lang == lang, Item.trust == TrustStatus.verified)
    )
    lexemes = db.scalar(
        select(func.count()).where(Lexeme.lang == lang, Lexeme.trust == TrustStatus.verified)
    )
    return items or 0, lexemes or 0


def test_revokes_only_that_language_and_records_why(engine: Engine, db: Session) -> None:
    sw_before = verified(db, "sw")
    ki_items, ki_lexemes = verified(db, "ki")
    assert ki_items > 0 and ki_lexemes > 0
    report = revoke(db, lang="ki", reviewer_email="owner@example.com", reason=REASON)
    db.commit()
    assert (len(report.items), len(report.lexemes)) == (ki_items, ki_lexemes)
    assert verified(db, "ki") == (0, 0)
    assert verified(db, "sw") == sw_before

    decisions = db.scalars(
        select(ReviewDecision).where(ReviewDecision.decision == DecisionKind.revoke)
    ).all()
    assert len(decisions) == ki_items + ki_lexemes
    assert all(d.reasons == [REASON] for d in decisions)
    item = db.get(Item, report.items[0])
    assert item is not None and item.reviewed_by == []
    # Items and lexemes wait in the queue for a native reviewer (lexeme tasks since M7-07).
    open_item_tasks = db.scalar(
        select(func.count()).where(
            ReviewTask.item_id.in_(report.items), ReviewTask.status == "open"
        )
    )
    assert open_item_tasks == ki_items
    lexeme_tasks = db.scalars(
        select(ReviewTask).where(ReviewTask.lexeme_id.in_(report.lexemes))
    ).all()
    assert len(lexeme_tasks) == ki_lexemes
    assert {(t.status, t.kind.value) for t in lexeme_tasks} == {("open", "lexeme")}

    # Learners no longer get them (rule 1: verified only).
    lesson = client(engine).get(f"/v1/lessons/{item.lesson_id}")
    assert lesson.status_code == 404 or not any(
        i["id"] == item.id for i in lesson.json().get("items", [])
    )


def test_export_writes_it_to_content_and_a_reload_keeps_it(db: Session, tmp_path: Path) -> None:
    content = tmp_path / "content"
    shutil.copytree(CONTENT, content, ignore=shutil.ignore_patterns("package.json", ".DS_Store"))
    report = revoke(db, lang="ki", reviewer_email="owner@example.com", reason=REASON)
    db.commit()
    export_content(db, content)
    lexicon = [
        json.loads(line)
        for line in (content / "lexicon" / "ki.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert {e["trust"] for e in lexicon} == {"pending_review"}
    assert not any("reviewed_by" in e for e in lexicon)
    again = load_content(db, content)
    db.commit()
    assert again.changed == 0
    db.expire_all()
    assert verified(db, "ki") == (0, 0)
    item = db.get(Item, report.items[0])
    assert item is not None and item.trust is TrustStatus.pending_review


def test_guards(db: Session) -> None:
    with pytest.raises(RevokeError, match="reason"):
        revoke(db, lang="ki", reviewer_email="owner@example.com", reason=" ")
    with pytest.raises(RevokeError, match="no user"):
        revoke(db, lang="ki", reviewer_email="nobody@example.com", reason=REASON)
    # Another signer's approvals are left alone.
    assert (
        revoke(
            db, lang="ki", reviewer_email="owner@example.com", reason=REASON, signed_by="user:x"
        ).items
        == []
    )
    # The reviewer desk can't send a revoke.
    task = db.scalars(select(ReviewTask).where(ReviewTask.status == "open")).first()
    assert task is not None
    with pytest.raises(DecisionError, match=r"tamka\.trust\.revoke"):
        decide(db, task, task.id, DecisionKind.revoke, None, [], None)


def test_cli_dry_run_saves_nothing(
    engine: Engine, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tamka.trust.revoke.get_engine", lambda: engine)
    args = ["--lang", "ki", "--by", "owner@example.com", "--reason", REASON]
    assert main([*args, "--dry-run"]) == 0
    db.expire_all()
    assert verified(db, "ki") != (0, 0)
    assert main(args) == 0
    db.expire_all()
    assert verified(db, "ki") == (0, 0)
