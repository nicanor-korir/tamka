"""M1-02: the content loader is idempotent, NFC-normalises and keeps trust and history."""

import json
import shutil
import unicodedata
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, delete, func, select, text
from sqlalchemy.orm import Session

from alembic import command
from tamka.content.load import ContentError, load_content
from tamka.models import (
    AudioAsset,
    Item,
    ItemLexeme,
    ItemRevision,
    Language,
    Lesson,
    Lexeme,
    ReviewTask,
    TrustStatus,
    Unit,
)
from tests.dbutil import FIXTURE_CONTENT, LIVE_CONTENT, alembic_config, scratch_database

pytestmark = pytest.mark.usefixtures("require_db")

REAL_CONTENT = FIXTURE_CONTENT
KI_UNIT = "ki/unit-01-greetings.json"


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with scratch_database("tamka_test_loader") as url:
        command.upgrade(alembic_config(url), "head")
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    """Each test starts from an empty content schema."""
    with engine.begin() as conn:
        for model in (ReviewTask, AudioAsset, ItemLexeme, ItemRevision, Item, Lesson, Unit):
            conn.execute(delete(model))
        conn.execute(delete(Lexeme))
        conn.execute(delete(Language))
    with Session(engine) as session:
        yield session


@pytest.fixture
def content(tmp_path: Path) -> Path:
    root = tmp_path / "content"
    shutil.copytree(REAL_CONTENT, root, ignore=shutil.ignore_patterns("package.json", ".DS_Store"))
    return root


def load(db: Session, root: Path, **kw: Any) -> Any:
    report = load_content(db, root, **kw)
    db.commit()
    return report


def edit_unit(root: Path, rel: str, fn: Callable[[dict[str, Any]], None]) -> None:
    path = root / rel
    unit = json.loads(path.read_text(encoding="utf-8"))
    fn(unit)
    path.write_text(json.dumps(unit, ensure_ascii=False, indent=2), encoding="utf-8")


def first_item(unit: dict[str, Any]) -> dict[str, Any]:
    item: dict[str, Any] = unit["lessons"][0]["items"][0]
    return item


def item(db: Session, iid: str) -> Item:
    db.expire_all()
    row = db.get(Item, iid)
    assert row is not None
    return row


def count(db: Session, model: Any) -> int:
    return int(db.scalar(select(func.count()).select_from(model)) or 0)


# ───────────── loading the real seeds ─────────────


def test_loads_real_content(db: Session, content: Path) -> None:
    report = load(db, content)
    assert count(db, Language) == 5
    assert count(db, Unit) == 4
    assert count(db, Lexeme) == 39
    assert count(db, Item) == 63
    assert count(db, ItemRevision) == 63
    assert report.counts["items"].inserted == 63
    lx = db.get(Lexeme, "ki.ni_wega")
    assert lx is not None
    assert lx.text == "Nĩ wega"
    assert lx.text_folded == "ni wega"


def test_live_content_loads(db: Session) -> None:
    """The real content/ (not the fixture copy) loads cleanly and reloads as a no-op."""
    first = load(db, LIVE_CONTENT)
    assert first.counts["items"].changed + first.counts["items"].unchanged > 0
    assert first.behind == [] and first.stale == []
    assert load(db, LIVE_CONTENT).changed == 0


def test_second_run_changes_nothing(db: Session, content: Path) -> None:
    load(db, content)
    before = db.execute(text("SELECT id, updated_at FROM items ORDER BY id")).all()
    report = load(db, content)
    assert report.changed == 0, report.summary()
    assert report.revisions_bumped == []
    assert db.execute(text("SELECT id, updated_at FROM items ORDER BY id")).all() == before
    assert count(db, ItemRevision) == 63


def test_item_lexemes_and_positions(db: Session, content: Path) -> None:
    load(db, content)
    row = item(db, "ki.u01.l01.i01")
    assert row.position == 1
    links = db.scalars(select(ItemLexeme.lexeme_id).where(ItemLexeme.item_id == row.id)).all()
    assert links == ["ki.wi_mwega"]


def test_strings_are_nfc_normalised(db: Session, content: Path) -> None:
    def to_nfd(u: dict[str, Any]) -> None:
        first_item(u)["explanation"] = unicodedata.normalize("NFD", first_item(u)["explanation"])
        first_item(u)["prompt"]["text"] = unicodedata.normalize(
            "NFD", first_item(u)["prompt"]["text"]
        )

    edit_unit(content, KI_UNIT, to_nfd)
    load(db, content)
    row = item(db, "ki.u01.l01.i01")
    assert row.prompt["text"] == unicodedata.normalize("NFC", row.prompt["text"])
    assert row.prompt["text"] == "Wĩ mwega?"
    assert row.revision == 1  # NFD vs NFC is not a content change


# ───────────── trust and revisions ─────────────


def test_text_change_resets_to_pending_and_keeps_history(db: Session, content: Path) -> None:
    load(db, content)
    assert item(db, "ki.u01.l01.i01").trust is TrustStatus.verified

    edit_unit(content, KI_UNIT, lambda u: first_item(u).update(explanation="Edited explanation."))
    report = load(db, content)

    row = item(db, "ki.u01.l01.i01")
    assert row.revision == 2
    assert row.trust is TrustStatus.pending_review
    assert row.reviewed_by == []
    assert "ki.u01.l01.i01" in report.reset_to_pending
    revs = db.scalars(
        select(ItemRevision.revision).where(ItemRevision.item_id == row.id).order_by("revision")
    ).all()
    assert revs == [1, 2]


def test_signed_text_change_stays_verified(db: Session, content: Path) -> None:
    load(db, content)

    def signed_edit(u: dict[str, Any]) -> None:
        first_item(u).update(explanation="Edited explanation.", reviewed_revision=2)

    edit_unit(content, KI_UNIT, signed_edit)
    load(db, content)
    row = item(db, "ki.u01.l01.i01")
    assert row.revision == 2
    assert row.trust is TrustStatus.verified
    assert row.reviewed_by == ["owner"]


def test_list_signature_verifies_the_edit_at_either_revision(db: Session, content: Path) -> None:
    """`reviewed_revision: [1, 2]`: the owner's edit of verified text is signed at revision 2 where
    the old text was loaded (staging) and at revision 1 in a database loaded from scratch."""
    load(db, content)

    def owner_edit(u: dict[str, Any]) -> None:
        first_item(u).update(explanation="Owner's new wording.", reviewed_revision=[1, 2])

    edit_unit(content, KI_UNIT, owner_edit)
    load(db, content)
    row = item(db, "ki.u01.l01.i01")
    assert (row.revision, row.trust, row.reviewed_by) == (2, TrustStatus.verified, ["owner"])
    # A later unsigned edit is revision 3, which the list doesn't sign.
    edit_unit(content, KI_UNIT, lambda u: first_item(u).update(explanation="Edited again."))
    load(db, content)
    assert item(db, "ki.u01.l01.i01").trust is TrustStatus.pending_review


def test_list_signature_verifies_a_fresh_load(db: Session, content: Path) -> None:
    edit_unit(
        content,
        KI_UNIT,
        lambda u: first_item(u).update(
            explanation="Owner's new wording.", reviewed_revision=[1, 2]
        ),
    )
    load(db, content)
    row = item(db, "ki.u01.l01.i01")
    assert (row.revision, row.trust) == (1, TrustStatus.verified)


def test_stale_signature_does_not_verify_an_edit(db: Session, content: Path) -> None:
    """reviewed_by left over from revision 1 doesn't sign revision 2."""
    load(db, content)
    edit_unit(content, KI_UNIT, lambda u: first_item(u).update(explanation="Edited."))
    load(db, content)
    edit_unit(content, KI_UNIT, lambda u: first_item(u).update(explanation="Edited again."))
    load(db, content)
    row = item(db, "ki.u01.l01.i01")
    assert (row.revision, row.trust) == (3, TrustStatus.pending_review)


def test_reviewer_decision_in_db_is_not_downgraded_by_json(db: Session, content: Path) -> None:
    edit_unit(content, KI_UNIT, lambda u: first_item(u).update(trust="pending_review"))
    load(db, content)
    assert item(db, "ki.u01.l01.i01").trust is TrustStatus.pending_review
    # A reviewer approves in the app (M5); JSON hasn't been exported yet.
    db.execute(text("UPDATE items SET trust = 'verified' WHERE id = 'ki.u01.l01.i01'"))
    db.commit()
    load(db, content)
    assert item(db, "ki.u01.l01.i01").trust is TrustStatus.verified


def test_json_rejection_is_applied(db: Session, content: Path) -> None:
    load(db, content)
    edit_unit(content, KI_UNIT, lambda u: first_item(u).update(trust="rejected"))
    load(db, content)
    assert item(db, "ki.u01.l01.i01").trust is TrustStatus.rejected


def test_unsigned_verified_new_item_loads_as_pending(db: Session, content: Path) -> None:
    edit_unit(content, KI_UNIT, lambda u: first_item(u).pop("reviewed_by"))
    load(db, content)
    assert item(db, "ki.u01.l01.i01").trust is TrustStatus.pending_review


def test_lexeme_text_change_bumps_revision(db: Session, content: Path) -> None:
    load(db, content)
    path = content / "lexicon" / "ki.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    rows[0]["notes"] = "Notes are metadata, not content."
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    load(db, content)
    db.expire_all()
    lx = db.get(Lexeme, rows[0]["id"])
    assert lx is not None
    assert (lx.revision, lx.trust) == (1, TrustStatus.verified)

    rows[0]["gloss_en"] = rows[0]["gloss_en"] + " (edited)"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    load(db, content)
    db.expire_all()
    lx = db.get(Lexeme, rows[0]["id"])
    assert lx is not None
    assert (lx.revision, lx.trust) == (2, TrustStatus.pending_review)


# ───────────── other behaviour ─────────────


def test_reordering_items_respects_unique_positions(db: Session, content: Path) -> None:
    load(db, content)
    edit_unit(content, KI_UNIT, lambda u: u["lessons"][0]["items"].reverse())
    load(db, content)
    row = item(db, "ki.u01.l01.i01")
    assert row.position == 9
    assert row.revision == 1


def test_audio_status(db: Session, content: Path) -> None:
    load(db, content)
    assert item(db, "ki.u01.l01.i01").audio_status == "missing"  # prompt.audio true
    choose_target = db.scalars(select(Item).where(Item.type == "choose_target")).first()
    assert choose_target is not None and choose_target.audio_status == "not_needed"
    # A servable clip makes an item ready (P2: the status follows the clips); a re-run keeps it.
    db.execute(
        text(
            "INSERT INTO audio_assets (item_id, source, storage_key, sha256)"
            " VALUES ('ki.u01.l01.i01', 'native', 'audio/ki/x/native-aaaaaaaaaaaa.opus', 'a')"
        )
    )
    db.commit()
    load(db, content)
    assert item(db, "ki.u01.l01.i01").audio_status == "ready"
    load(db, content)
    assert item(db, "ki.u01.l01.i01").audio_status == "ready"
    # Only clips learners may hear count: a draft nobody approved doesn't.
    db.execute(text("DELETE FROM audio_assets"))
    db.execute(
        text(
            "INSERT INTO audio_assets (item_id, source, storage_key, sha256, listen_status)"
            " VALUES ('ki.u01.l01.i01', 'synthetic', 'audio/ki/x/s.opus', 's', 'pending')"
        )
    )
    db.commit()
    load(db, content)
    assert item(db, "ki.u01.l01.i01").audio_status == "missing"


def test_only_verified_skips_pending_items(db: Session, content: Path) -> None:
    report = load(db, content, only_verified=True)
    assert report.counts["items"].skipped == 7  # sw unit 2 items still pending_review
    assert db.scalar(select(func.count()).where(Item.trust != TrustStatus.verified)) == 0


def test_only_verified_opens_no_review_tasks(db: Session, content: Path) -> None:
    """Production has no review queue: unreviewed words load (items need them) without tasks."""
    path = content / "lexicon" / "ki.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    rows[0]["trust"] = "pending_review"
    rows[0].pop("reviewed_by", None)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    report = load(db, content, only_verified=True)
    lx = db.get(Lexeme, rows[0]["id"])
    assert lx is not None and lx.trust is TrustStatus.pending_review
    assert report.tasks_opened == []
    assert db.scalar(select(func.count()).select_from(ReviewTask)) == 0
    # The same content loaded for staging opens the word's task.
    assert rows[0]["id"] in load(db, content).tasks_opened


def test_only_verified_withdraws_a_served_item_the_json_rejects(db: Session, content: Path) -> None:
    """Production (M7-04): a rejection that reaches git stops the item being served there."""
    load(db, content, only_verified=True)
    assert item(db, "ki.u01.l01.i01").trust is TrustStatus.verified
    edit_unit(content, KI_UNIT, lambda u: first_item(u).update(trust="rejected"))
    report = load(db, content, only_verified=True)
    assert report.withdrawn == ["ki.u01.l01.i01"]
    db.expire_all()
    assert item(db, "ki.u01.l01.i01").trust is TrustStatus.rejected
    # Idempotent: the next load has nothing more to withdraw.
    assert load(db, content, only_verified=True).withdrawn == []


def test_only_verified_keeps_the_last_verified_text_until_an_edit_is_signed(
    db: Session, content: Path
) -> None:
    load(db, content, only_verified=True)
    edit_unit(content, KI_UNIT, lambda u: first_item(u).update(explanation="Edited, unsigned."))
    report = load(db, content, only_verified=True)
    assert report.withdrawn == []
    db.expire_all()
    row = item(db, "ki.u01.l01.i01")
    assert (row.revision, row.trust) == (1, TrustStatus.verified)
    assert row.explanation != "Edited, unsigned."


def test_unknown_lexeme_is_an_error(db: Session, content: Path) -> None:
    edit_unit(content, KI_UNIT, lambda u: first_item(u).update(lexemes=["ki.not_a_lexeme"]))
    with pytest.raises(ContentError, match=r"ki\.u01\.l01\.i01.*ki\.not_a_lexeme"):
        load_content(db, content)
    db.rollback()


def test_stale_rows_are_reported_not_deleted(db: Session, content: Path) -> None:
    load(db, content)
    edit_unit(content, KI_UNIT, lambda u: u["lessons"][0]["items"].pop())
    report = load(db, content)
    assert "item ki.u01.l01.i09" in report.stale
    assert db.get(Item, "ki.u01.l01.i09") is not None


def test_not_a_content_dir(db: Session, tmp_path: Path) -> None:
    with pytest.raises(ContentError, match=r"languages\.json"):
        load_content(db, tmp_path)
