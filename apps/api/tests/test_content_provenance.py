"""M8-01: generated drafts (item `provenance`, source "gen") flow through load and export.

The generated unit file is the generation CLI's golden output (ml/tests/test_generate.py keeps it
equal to what the CLI writes for the frozen fixture content, using a fake LLM).
"""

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
from tamka.models import Item, ReviewTask, TaskKind, TrustStatus
from tamka.trust.provenance import item_origins
from tests.dbutil import API_DIR, FIXTURE_CONTENT, alembic_config, scratch_database

pytestmark = pytest.mark.usefixtures("require_db")

GENERATED = (
    API_DIR.parent.parent
    / "ml"
    / "tests"
    / "fixtures"
    / "generated"
    / "sw"
    / "unit-01-greetings.json"
)
UNIT = "sw/unit-01-greetings.json"


@pytest.fixture
def content(tmp_path: Path) -> Path:
    root = tmp_path / "content"
    shutil.copytree(FIXTURE_CONTENT, root, ignore=shutil.ignore_patterns("package.json"))
    shutil.copy(GENERATED, root / UNIT)
    return root


@pytest.fixture
def db() -> Iterator[Session]:
    with scratch_database("tamka_test_provenance") as url:
        command.upgrade(alembic_config(url), "head")
        engine: Engine = create_engine(url)
        with Session(engine) as session:
            yield session
        engine.dispose()


def generated_entry(root: Path) -> dict[str, Any]:
    unit = json.loads((root / UNIT).read_text(encoding="utf-8"))
    entry: dict[str, Any] = unit["lessons"][0]["items"][-1]
    assert entry["provenance"]["source"] == "gen"
    return entry


def edit_generated(root: Path, fn: Any) -> None:
    path = root / UNIT
    unit = json.loads(path.read_text(encoding="utf-8"))
    fn(unit["lessons"][0]["items"][-1])
    path.write_text(json.dumps(unit, ensure_ascii=False, indent=2), encoding="utf-8")


def test_loader_stores_provenance_and_opens_a_review_task(db: Session, content: Path) -> None:
    entry = generated_entry(content)
    report = load_content(db, content)
    db.commit()
    item = db.get(Item, entry["id"])
    assert item is not None
    assert item.provenance == entry["provenance"]
    assert item.trust is TrustStatus.pending_review and item.revision == 1
    task = db.scalar(select(ReviewTask).where(ReviewTask.item_id == item.id))
    assert task is not None and task.kind is TaskKind.new_content and task.status == "open"
    assert entry["id"] in report.tasks_opened
    # Authored items keep an empty provenance.
    authored = db.get(Item, "sw.u01.l01.i01")
    assert authored is not None and authored.provenance == {}


def test_generated_items_have_origin_ai_generated(db: Session, content: Path) -> None:
    entry = generated_entry(content)
    load_content(db, content)
    db.commit()
    origins = item_origins(db, [entry["id"], "sw.u01.l01.i01"])
    assert origins[entry["id"]] == "ai_generated"
    assert origins["sw.u01.l01.i01"] != "ai_generated"


def test_provenance_change_keeps_revision_and_trust(db: Session, content: Path) -> None:
    entry = generated_entry(content)
    load_content(db, content)
    db.commit()
    item = db.get(Item, entry["id"])
    assert item is not None
    item.trust = TrustStatus.verified  # as if reviewers approved it in the app
    item.reviewed_by = ["user:a", "user:b"]
    db.commit()

    edit_generated(content, lambda e: e["provenance"]["scores"].update(confidence=0.5))
    report = load_content(db, content)
    db.commit()
    db.refresh(item)
    assert item.revision == 1 and item.trust is TrustStatus.verified
    assert item.provenance["scores"]["confidence"] == 0.5
    assert report.revisions_bumped == [] and report.reset_to_pending == []


def test_export_round_trip_keeps_provenance(db: Session, content: Path) -> None:
    entry = generated_entry(content)
    load_content(db, content)
    db.commit()
    item = db.get(Item, entry["id"])
    assert item is not None
    item.trust = TrustStatus.verified
    item.reviewed_by = ["user:a", "user:b"]
    db.commit()

    export_content(db, content)
    exported = generated_entry(content)
    assert exported["provenance"] == entry["provenance"]
    assert exported["trust"] == "verified" and exported["reviewed_by"] == ["user:a", "user:b"]

    report = load_content(db, content)
    db.commit()
    assert report.changed == 0
    db.refresh(item)
    assert item.provenance == entry["provenance"] and item.trust is TrustStatus.verified
