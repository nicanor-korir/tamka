"""`tamka.content.export`: reviewer decisions round-trip to content/ and back without changes."""

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from alembic import command
from tamka.content.export import export_content
from tamka.content.load import load_content
from tamka.models import DecisionKind, Item, ReviewTask, TrustStatus, User
from tamka.trust.service import decide
from tests.dbutil import FIXTURE_CONTENT, alembic_config, scratch_database

pytestmark = pytest.mark.usefixtures("require_db")
REAL_CONTENT = FIXTURE_CONTENT


@pytest.fixture
def content(tmp_path: Path) -> Path:
    root = tmp_path / "content"
    shutil.copytree(REAL_CONTENT, root, ignore=shutil.ignore_patterns("package.json", ".DS_Store"))
    return root


@pytest.fixture
def db(content: Path) -> Iterator[Session]:
    with scratch_database("tamka_test_export") as url:
        command.upgrade(alembic_config(url), "head")
        engine: Engine = create_engine(url)
        with Session(engine) as session:
            load_content(session, content)
            session.commit()
            yield session
        engine.dispose()


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*.json*"))}


def reviewers(db: Session, n: int) -> list[User]:
    users = [User(email=f"r{i}@example.com") for i in range(n)]
    db.add_all(users)
    db.flush()
    return users


def task_of(db: Session, item_id: str) -> ReviewTask:
    task = db.scalar(
        select(ReviewTask).where(ReviewTask.item_id == item_id, ReviewTask.status == "open")
    )
    assert task is not None
    return task


def unit_entry(root: Path, item_id: str) -> dict[str, Any]:
    for path in root.glob("*/unit-*.json"):
        for lesson in json.loads(path.read_text(encoding="utf-8"))["lessons"]:
            for entry in lesson["items"]:
                if entry["id"] == item_id:
                    found: dict[str, Any] = entry
                    return found
    raise KeyError(item_id)


def pending_item(db: Session) -> Item:
    item = db.scalars(
        select(Item).where(Item.trust == TrustStatus.pending_review).order_by(Item.id)
    ).first()
    assert item is not None
    return item


def test_export_right_after_load_changes_nothing(db: Session, content: Path) -> None:
    before = snapshot(content)
    report = export_content(db, content)
    assert (report.items, report.lexemes, report.files) == ([], [], [])
    assert snapshot(content) == before


def test_approvals_round_trip(db: Session, content: Path) -> None:
    item = pending_item(db)
    a, b = reviewers(db, 2)
    for r in (a, b):
        decide(db, task_of(db, item.id), r.id, DecisionKind.approve, "standard", [], None)
    db.commit()
    before = snapshot(content)
    report = export_content(db, content)
    assert report.items == [item.id] and report.corrected == []
    entry = unit_entry(content, item.id)
    assert entry["trust"] == "verified"
    assert entry["reviewed_by"] == [f"user:{a.id}", f"user:{b.id}"]
    assert "reviewed_revision" not in entry  # revision 1 is the default
    changed = {k for k, v in snapshot(content).items() if before[k] != v}
    assert changed == {str(Path(report.files[0]))}
    # Loading the exported JSON is a no-op and keeps the item verified.
    again = load_content(db, content)
    db.commit()
    assert again.changed == 0 and again.behind == []
    db.expire_all()
    stored = db.get(Item, item.id)
    assert stored is not None and stored.trust is TrustStatus.verified


def test_list_signature_is_kept(db: Session, content: Path) -> None:
    """An entry signed `reviewed_revision: [1, 2]` keeps its list when the database's revision is in
    it, so the nightly export doesn't turn it back into a number a fresh load wouldn't sign."""
    verified = db.scalars(
        select(Item).where(Item.trust == TrustStatus.verified).order_by(Item.id)
    ).first()
    assert verified is not None
    path = next(p for p in content.glob("*/unit-*.json") if verified.id in p.read_text("utf-8"))
    unit = json.loads(path.read_text(encoding="utf-8"))
    for lesson in unit["lessons"]:
        for entry in lesson["items"]:
            if entry["id"] == verified.id:
                entry["reviewed_revision"] = [1, 2]
    path.write_text(json.dumps(unit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = export_content(db, content)
    assert verified.id not in report.items
    assert unit_entry(content, verified.id)["reviewed_revision"] == [1, 2]


def test_correction_round_trip(db: Session, content: Path) -> None:
    item = pending_item(db)
    a, b = reviewers(db, 2)
    new_text = (item.explanation or "") + " Corrected."
    decide(
        db, task_of(db, item.id), a.id, DecisionKind.edit, "standard", [], {"explanation": new_text}
    )
    decide(db, task_of(db, item.id), b.id, DecisionKind.approve, "standard", [], None)
    db.commit()
    report = export_content(db, content)
    assert report.corrected == [item.id]
    entry = unit_entry(content, item.id)
    assert (entry["explanation"], entry["trust"], entry["reviewed_revision"]) == (
        new_text,
        "verified",
        2,
    )
    again = load_content(db, content)
    db.commit()
    assert again.changed == 0 and again.behind == []
    db.expire_all()
    stored = db.get(Item, item.id)
    assert stored is not None and (stored.revision, stored.trust) == (2, TrustStatus.verified)


def test_rejection_round_trip(db: Session, content: Path) -> None:
    item = pending_item(db)
    (a,) = reviewers(db, 1)
    decide(db, task_of(db, item.id), a.id, DecisionKind.reject, None, ["unnatural"], None)
    db.commit()
    export_content(db, content)
    entry = unit_entry(content, item.id)
    assert entry["trust"] == "rejected" and "reviewed_by" not in entry
    again = load_content(db, content)
    db.commit()
    assert again.changed == 0


def test_dry_run_writes_nothing(db: Session, content: Path) -> None:
    item = pending_item(db)
    (a,) = reviewers(db, 1)
    decide(db, task_of(db, item.id), a.id, DecisionKind.reject, None, ["spelling"], None)
    db.commit()
    before = snapshot(content)
    report = export_content(db, content, write=False)
    assert report.items == [item.id]
    assert snapshot(content) == before
