"""Words from a published source (owner decisions 2026-11-24: the Hollis 1909 Nandi words).

They enter as `pending_review` with `sources: ["hollis1909"]`, each gets a word review task, a
lead's approval verifies them, `form_short`/`variants` (content-only fields) survive the export,
homographs (same text, different ids) are two words, and the word page credits the source.
Placeholder strings in brackets are test data, not language content.
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from tamka.content.export import export_content
from tamka.content.load import load_content
from tamka.models import Item, Lexeme, TaskKind, TrustStatus
from tamka.trust.lexemes import open_lexeme_task
from tamka.trust.provenance import PUBLISHED_SOURCES, lexeme_origin, source_credits
from tests.dbutil import FIXTURE_CONTENT, LIVE_CONTENT, loaded_template, scratch_database
from tests.test_lexeme_review import as_user, copy_content, decide, learner, lexicon_lines

HOLLIS = "Source: A. C. Hollis, The Nandi (1909)"
WORDS = ("kln-nandi.src_word", "kln-nandi.src_word_2")  # homographs: one text, two ids


# ───────────── pure helpers (no database) ─────────────


def test_published_sources_are_credited_and_count_as_person() -> None:
    assert PUBLISHED_SOURCES["hollis1909"] == HOLLIS
    assert source_credits(["hollis1909"]) == [HOLLIS]
    assert source_credits(["owner", "hollis1909", "hollis1909"]) == [HOLLIS]  # once
    assert source_credits(["owner"]) == [] and source_credits([]) == []
    assert lexeme_origin(["hollis1909"]) == "person"  # human-written, not "Source not recorded"
    assert lexeme_origin(["hollis1909", "seed-kit"]) == "ai_assisted"  # the worst case still wins


def test_live_hollis_words_are_never_verified_without_a_signature() -> None:
    """content/lexicon/kln-nandi.jsonl: a Hollis word is trusted only on a reviewer's signature.
    It is pending, or rejected, or verified and signed (`reviewed_by`: the Nandi lead, `owner`,
    who verified Hollis words directly on 2026-11-25, or reviewers via the app's export). A
    source import never signs: no verified word without a signature, no signature on a word
    that isn't verified, and a `verification` record (the owner's file) agrees with `trust`."""
    rows = [
        json.loads(line)
        for line in (LIVE_CONTENT / "lexicon" / "kln-nandi.jsonl").read_text("utf-8").splitlines()
        if line.strip()
    ]
    hollis = [r for r in rows if "hollis1909" in r["sources"]]
    assert hollis
    for row in hollis:
        assert row["dialect"] == "nandi", row["id"]
        assert row["trust"] in ("pending_review", "verified", "rejected"), row["id"]
        signed = bool(row.get("reviewed_by"))
        if row["trust"] == "verified":
            assert signed, row["id"]
            assert all(isinstance(r, str) and r for r in row["reviewed_by"]), row["id"]
        else:
            assert "reviewed_by" not in row and "reviewed_revision" not in row, row["id"]
        if "verification" in row:
            decision = row["verification"]["decision"]
            assert decision == row["trust"], row["id"]


# ───────────── database ─────────────

db_only = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_srcwords_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_srcwords", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def _source_word(lexeme_id: str, gloss: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": lexeme_id,
        "lang": "kln-nandi",
        "text": "[source word]",
        "gloss_en": gloss,
        "pos": "noun",
        **extra,
        "dialect": "nandi",
        "register": "neutral",
        "trust": "pending_review",
        "sources": ["hollis1909"],
    }


def _add_source_words(root: Path) -> None:
    path = root / "lexicon" / "kln-nandi.jsonl"
    rows = lexicon_lines(root, "kln-nandi")
    rows += [
        _source_word(WORDS[0], "[a meaning]", form_short="[short]", variants=["[variant]"]),
        _source_word(WORDS[1], "[another meaning]"),
    ]
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")


@db_only
def test_source_words_load_pending_with_tasks_and_leave_verified_items_alone(
    db: Session, tmp_path: Path
) -> None:
    before = {i.id: (i.trust, i.revision) for i in db.scalars(select(Item))}
    root = copy_content(tmp_path)
    _add_source_words(root)
    report = load_content(db, root)
    db.commit()
    assert report.counts["lexemes"].inserted == 2
    assert set(WORDS) <= set(report.tasks_opened)
    assert report.reset_to_pending == [] and report.revisions_bumped == []
    for lid in WORDS:  # homographs: both load, each with its own word task
        lexeme = db.get(Lexeme, lid)
        assert lexeme is not None and lexeme.text == "[source word]"
        assert (lexeme.trust, lexeme.sources) == (TrustStatus.pending_review, ["hollis1909"])
        task = open_lexeme_task(db, lid)
        assert task is not None and (task.kind, task.lang) == (TaskKind.lexeme, "kln-nandi")
    assert {i.id: (i.trust, i.revision) for i in db.scalars(select(Item))} == before
    assert load_content(db, root).changed == 0


@db_only
def test_lead_approval_verifies_and_export_keeps_source_forms(
    engine: Engine, db: Session, tmp_path: Path
) -> None:
    root = copy_content(tmp_path)
    _add_source_words(root)
    load_content(db, root)
    db.commit()
    hidden = learner(engine).get(f"/v1/lexicon/{WORDS[0]}")
    assert (hidden.status_code, hidden.json()["error"]["code"]) == (404, "lexeme_not_found")

    lead = as_user(engine, db, "lead@example.com", "kln-nandi/nandi", lead=True)
    task = open_lexeme_task(db, WORDS[0])
    assert task is not None
    res = decide(lead, str(task.id), "approve", dialect="nandi").json()
    assert (res["item_trust"], res["approvals_needed"]) == ("verified", 2)
    db.expire_all()

    page = learner(engine).get(f"/v1/lexicon/{WORDS[0]}")
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["credits"] == [HOLLIS] and body["word"]["origin"] == "person"

    out = export_content(db, root)
    assert WORDS[0] in out.lexemes
    entry = next(r for r in lexicon_lines(root, "kln-nandi") if r["id"] == WORDS[0])
    assert (entry["form_short"], entry["variants"]) == ("[short]", ["[variant]"])
    assert entry["trust"] == "verified" and entry["reviewed_by"]
    again = load_content(db, root)
    db.commit()
    assert again.changed == 0, again.summary()
