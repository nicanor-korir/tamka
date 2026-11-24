"""M7-07: lexeme review in the reviewer desk and "Suggest a word".

Decisions on words follow the item rules (two approvals, a lead counts as two, owner-seeded
needs one, any reject removes it, an edit is a new revision); a suggested word is a pending
lexeme that its suggester can't decide and that learners never see until it's verified.
Placeholder strings in brackets are test data, not language content.
"""

import json
import shutil
import unicodedata
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from tamka.admin.__main__ import grant
from tamka.auth.session import Learner, encode_session
from tamka.content.export import export_content
from tamka.content.load import load_content
from tamka.core.settings import Settings
from tamka.models import (
    DecisionKind,
    Item,
    ItemLexeme,
    Lexeme,
    LexemeRevision,
    Report,
    ReviewDecision,
    ReviewTask,
    TaskKind,
    TrustStatus,
    User,
)
from tamka.storage import InMemoryObjectStore
from tamka.trust.api import suggest_limiter
from tamka.trust.lexemes import (
    clean_fields,
    ensure_lexeme_task,
    lexeme_slug,
    open_lexeme_task,
)
from tamka.trust.service import DecisionError, file_report, open_task
from tamka.trust.service import decide as service_decide
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.test_lessons_api import SECRET, make_client

CONTENT = FIXTURE_CONTENT
WORD = "sw.asante"  # seed-kit (needs two approvals); items sw.u01.l01.i03, .i08, .i09
LESSON = "sw.u01.l01"
OWNER_WORD = "kln-nandi.chamgei"  # sources ["owner"]: one approval


# ───────────── pure helpers (no database) ─────────────


def test_slug_follows_the_id_convention() -> None:
    assert lexeme_slug("Nĩ wega") == "ni_wega"
    assert lexeme_slug("Wĩ mwega?") == "wi_mwega"
    assert lexeme_slug("[new word]") == "new_word"
    assert lexeme_slug("???") == "word"
    assert len(lexeme_slug("x" * 200)) <= 40


def test_fields_are_nfc_and_validated() -> None:
    nfd = unicodedata.normalize("NFD", "[ĩ placeholder]")
    out = clean_fields({"text": f"  {nfd}  ", "gloss_en": "a placeholder"}, "sw", partial=False)
    assert out["text"] == unicodedata.normalize("NFC", "[ĩ placeholder]")
    assert (out["register"], out["pos"], out["notes"]) == ("neutral", None, None)
    for bad in ({"text": "", "gloss_en": "x"}, {"text": "x", "gloss_en": "x", "pos": "adverb"}):
        with pytest.raises(DecisionError):
            clean_fields(bad, "sw", partial=False)
    with pytest.raises(DecisionError, match="dialect"):
        clean_fields({"text": "x", "gloss_en": "y"}, "kln-nandi", partial=False)
    assert clean_fields({"gloss_en": "only this"}, "sw", partial=True) == {"gloss_en": "only this"}


# ───────────── database fixtures ─────────────

db_only = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_lexrev_tpl", CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_lexrev", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture(autouse=True)
def _limits() -> None:
    suggest_limiter.reset()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def as_user(engine: Engine, db: Session, email: str, *langs: str, lead: bool = False) -> TestClient:
    for lang in langs:
        code, _, dialect = lang.partition("/")
        grant(db, email, "reviewer", code, dialect or "standard", lead=lead)
    if not langs:
        db.add(User(email=email))
    db.commit()
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    c = make_client(engine, InMemoryObjectStore(), pending=False)
    c.cookies.set(
        "tamka_session", encode_session(Learner("user", user.id), Settings(session_secret=SECRET))
    )
    c.cookies.set("tamka_csrf", "csrf-token")
    c.headers["X-CSRF-Token"] = "csrf-token"
    return c


def learner(engine: Engine, pending: bool = False) -> TestClient:
    return make_client(engine, InMemoryObjectStore(), pending=pending)


def make_pending(db: Session, lexeme_id: str) -> str:
    """Send a verified word back to review (as a revocation would) and return its task id."""
    lexeme = db.get(Lexeme, lexeme_id)
    assert lexeme is not None
    lexeme.trust, lexeme.reviewed_by = TrustStatus.pending_review, []
    task = ensure_lexeme_task(db, lexeme)
    db.commit()
    return str(task.id)


def decide(c: TestClient, task_id: str, decision: str, **kw: Any) -> Any:
    return c.post(f"/v1/reviewer/tasks/{task_id}/decision", json={"decision": decision, **kw})


def queue_ids(c: TestClient) -> set[str]:
    return {t["id"] for t in c.get("/v1/reviewer/queue").json()["tasks"]}


def lesson_items(c: TestClient) -> set[str]:
    return {i["id"] for i in c.get(f"/v1/lessons/{LESSON}").json()["items"]}


def items_of(db: Session, lexeme_id: str) -> set[str]:
    return set(db.scalars(select(ItemLexeme.item_id).where(ItemLexeme.lexeme_id == lexeme_id)))


def suggest(c: TestClient, **kw: Any) -> Any:
    body = {"lang": "sw", "text": "[placeholder]", "gloss_en": "a placeholder", **kw}
    return c.post("/v1/reviewer/lexemes", json=body)


def copy_content(tmp_path: Path) -> Path:
    root = tmp_path / "content"
    shutil.copytree(CONTENT, root, ignore=shutil.ignore_patterns("package.json", ".DS_Store"))
    return root


def lexicon_lines(root: Path, lang: str) -> list[dict[str, Any]]:
    text = (root / "lexicon" / f"{lang}.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


# ───────────── loader tasks ─────────────


@db_only
def test_loader_opens_a_lexeme_task_and_a_signed_json_resolves_it(
    db: Session, tmp_path: Path
) -> None:
    assert db.scalar(select(ReviewTask).where(ReviewTask.lexeme_id.is_not(None))) is None
    root = copy_content(tmp_path)
    rows = lexicon_lines(root, "sw")
    entry = next(r for r in rows if r["id"] == WORD)
    entry["gloss_en"] += " (edited)"  # a content change: the old signature no longer applies
    path = root / "lexicon" / "sw.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    report = load_content(db, root)
    db.commit()
    assert WORD in report.tasks_opened
    task = open_lexeme_task(db, WORD)
    assert task is not None and (task.kind, task.lang) == (TaskKind.lexeme, "sw")
    assert load_content(db, root).tasks_opened == []  # once

    entry |= {"trust": "verified", "reviewed_by": ["owner"], "reviewed_revision": 2}
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    report = load_content(db, root)
    db.commit()
    assert WORD in report.tasks_resolved and open_lexeme_task(db, WORD) is None


# ───────────── the queue ─────────────


@db_only
def test_lesson_items_come_before_words_in_the_queue(engine: Engine, db: Session) -> None:
    """Priority first, then lesson items, then words, oldest first within each (2026-11-24):
    hundreds of AI candidate words must not bury the lesson items. `kind` still narrows."""
    word_task = make_pending(db, WORD)
    task = db.get(ReviewTask, uuid.UUID(word_task))
    assert task is not None
    task.created_at = datetime(2020, 1, 1, tzinfo=UTC)  # older than every item task
    db.commit()
    r = as_user(engine, db, "a@example.com", "sw")
    tasks = r.get("/v1/reviewer/queue", params={"lang": "sw"}).json()["tasks"]
    assert len(tasks) > 1 and tasks[-1]["id"] == word_task
    assert all(t["item_id"] and t["lexeme_id"] is None for t in tasks[:-1])
    words = r.get("/v1/reviewer/queue", params={"lang": "sw", "kind": "lexeme"}).json()["tasks"]
    assert [t["id"] for t in words] == [word_task]
    items = r.get("/v1/reviewer/queue", params={"lang": "sw", "kind": "item"}).json()["tasks"]
    assert [t["id"] for t in items] == [t["id"] for t in tasks[:-1]]


# ───────────── decisions ─────────────


@db_only
def test_two_approvals_verify_a_word_and_its_items_come_back(engine: Engine, db: Session) -> None:
    a = as_user(engine, db, "a@example.com", "sw")
    b = as_user(engine, db, "b@example.com", "sw")
    task_id = make_pending(db, WORD)
    used = items_of(db, WORD)
    assert used and not used & lesson_items(learner(engine))  # rule 1: its items are out

    summary = next(t for t in a.get("/v1/reviewer/queue").json()["tasks"] if t["id"] == task_id)
    assert (summary["kind"], summary["lexeme_id"], summary["item_id"]) == ("lexeme", WORD, None)
    assert (summary["title"], summary["approvals_needed"]) == ("Asante", 2)
    detail = a.get(f"/v1/reviewer/tasks/{task_id}").json()
    assert detail["item"] is None and detail["lexeme"]["id"] == WORD
    assert detail["lexeme"]["register"] == "neutral" and detail["lexeme"]["suggested"] is False
    assert {u["id"] for u in detail["used_by"]} == used
    words = a.get("/v1/reviewer/queue", params={"kind": "lexeme"}).json()["tasks"]
    assert {t["kind"] for t in words} == {"lexeme"}
    items = a.get("/v1/reviewer/queue", params={"kind": "item"}).json()["tasks"]
    assert items and task_id not in {t["id"] for t in items}

    first = decide(a, task_id, "approve", dialect="standard").json()
    assert (first["target"], first["item_trust"], first["approvals"]) == (
        "lexeme",
        "pending_review",
        1,
    )
    again = decide(a, task_id, "approve")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_decided")
    second = decide(b, task_id, "approve").json()
    assert (second["item_trust"], second["task_status"]) == ("verified", "resolved")
    db.expire_all()
    lexeme = db.get(Lexeme, WORD)
    assert lexeme is not None and len(lexeme.reviewed_by) == 2
    assert used <= lesson_items(learner(engine))


@db_only
def test_a_lead_approval_counts_as_two(engine: Engine, db: Session) -> None:
    lead = as_user(engine, db, "lead@example.com", "sw", lead=True)
    task_id = make_pending(db, WORD)
    res = decide(lead, task_id, "approve").json()
    assert (res["item_trust"], res["approvals"], res["approvals_needed"]) == ("verified", 2, 2)


@db_only
def test_owner_seeded_words_need_one_approval(engine: Engine, db: Session) -> None:
    r = as_user(engine, db, "nandi@example.com", "kln-nandi/nandi")
    task_id = make_pending(db, OWNER_WORD)
    detail = r.get(f"/v1/reviewer/tasks/{task_id}").json()
    assert detail["task"]["approvals_needed"] == 1
    assert decide(r, task_id, "approve", dialect="nandi").json()["item_trust"] == "verified"


@db_only
def test_edit_is_a_new_revision_and_round_trips_through_export(
    engine: Engine, db: Session, tmp_path: Path
) -> None:
    a = as_user(engine, db, "a@example.com", "sw")
    b = as_user(engine, db, "b@example.com", "sw")
    task_id = make_pending(db, WORD)
    assert decide(a, task_id, "edit").json()["error"]["code"] == "invalid_correction"
    res = decide(a, task_id, "edit", correction={"answer": {}})
    assert res.json()["error"]["code"] == "invalid_correction"
    res = decide(a, task_id, "edit", correction={"text": "Asante"})  # no change
    assert res.json()["error"]["code"] == "invalid_correction"

    gloss = unicodedata.normalize("NFD", "thank you [corrected ĩ]")
    res = decide(a, task_id, "edit", correction={"gloss_en": gloss, "pos": "interjection"}).json()
    assert (res["item_trust"], res["item_revision"], res["approvals"]) == ("pending_review", 2, 1)
    assert res["new_task_id"] in queue_ids(b) and res["new_task_id"] not in queue_ids(a)
    revisions = db.scalars(
        select(LexemeRevision.revision).where(LexemeRevision.lexeme_id == WORD)
    ).all()
    assert sorted(revisions) == [1, 2]
    done = decide(b, res["new_task_id"], "approve").json()
    assert (done["item_trust"], done["item_revision"]) == ("verified", 2)
    db.expire_all()
    lexeme = db.get(Lexeme, WORD)
    assert lexeme is not None
    assert lexeme.gloss_en == unicodedata.normalize("NFC", gloss)  # NFC before storage

    # The older JSON doesn't revert the correction.
    report = load_content(db, CONTENT)
    db.commit()
    assert WORD in report.behind
    db.expire_all()
    lexeme = db.get(Lexeme, WORD)
    assert lexeme is not None and (lexeme.revision, lexeme.trust) == (2, TrustStatus.verified)

    # Export writes the correction and signature to JSON; loading it changes nothing.
    root = copy_content(tmp_path)
    out = export_content(db, root)
    assert WORD in out.lexemes_corrected
    entry = next(r for r in lexicon_lines(root, "sw") if r["id"] == WORD)
    assert entry["gloss_en"] == lexeme.gloss_en and entry["reviewed_revision"] == 2
    assert entry["sources"] == ["seed-kit"] and entry["trust"] == "verified"
    again = load_content(db, root)
    db.commit()
    assert again.changed == 0 and again.behind == []


@db_only
def test_reject_needs_a_reason_and_keeps_items_out(engine: Engine, db: Session) -> None:
    a = as_user(engine, db, "a@example.com", "sw")
    task_id = make_pending(db, WORD)
    assert decide(a, task_id, "reject").status_code == 400
    res = decide(a, task_id, "reject", reasons=["spelling"]).json()
    assert (res["item_trust"], res["task_status"]) == ("rejected", "resolved")
    # Even with pending content on, a rejected word's items never show.
    assert not items_of(db, WORD) & lesson_items(learner(engine, pending=True))


@db_only
def test_skip_keeps_the_word_for_others(engine: Engine, db: Session) -> None:
    a = as_user(engine, db, "a@example.com", "sw")
    b = as_user(engine, db, "b@example.com", "sw")
    task_id = make_pending(db, WORD)
    res = decide(a, task_id, "skip").json()
    assert (res["task_status"], res["item_trust"]) == ("open", "pending_review")
    assert task_id not in queue_ids(a) and task_id in queue_ids(b)


@db_only
def test_other_languages_and_learners_cant_decide(engine: Engine, db: Session) -> None:
    ki = as_user(engine, db, "ki@example.com", "ki")
    plain = as_user(engine, db, "learner@example.com")
    task_id = make_pending(db, WORD)
    assert decide(ki, task_id, "approve").json()["error"]["code"] == "language_not_assigned"
    assert decide(plain, task_id, "approve").json()["error"]["code"] == "forbidden_role"


# ───────────── suggest a word ─────────────


@db_only
def test_a_suggested_word_is_pending_and_someone_else_reviews_it(
    engine: Engine, db: Session
) -> None:
    a = as_user(engine, db, "a@example.com", "sw")
    b = as_user(engine, db, "b@example.com", "sw")
    c = as_user(engine, db, "c@example.com", "sw")
    res = suggest(a, example="[placeholder sentence]", register="informal", pos="noun")
    assert res.status_code == 201, res.text
    body = res.json()
    assert (body["lexeme_id"], body["trust"]) == ("sw.placeholder", "pending_review")
    db.expire_all()
    lexeme = db.get(Lexeme, body["lexeme_id"])
    assert lexeme is not None
    assert (lexeme.sources, lexeme.register, lexeme.dialect) == (
        ["contributor"],
        "informal",
        "standard",
    )
    assert lexeme.notes == "Example: [placeholder sentence]"
    task = db.get(ReviewTask, body["task_id"])
    assert task is not None and task.kind is TaskKind.new_lexeme

    # Learners never see it until it's verified.
    words = learner(engine).get("/v1/lexicon", params={"q": "placeholder"}).json()["items"]
    assert body["lexeme_id"] not in {w["id"] for w in words}

    # The suggester can't review their own word; it's in everyone else's queue.
    assert body["task_id"] not in queue_ids(a) and body["task_id"] in queue_ids(b)
    own = decide(a, body["task_id"], "approve")
    assert (own.status_code, own.json()["error"]["code"]) == (403, "own_suggestion")
    assert b.get(f"/v1/reviewer/tasks/{body['task_id']}").json()["lexeme"]["suggested"] is True
    assert decide(b, body["task_id"], "approve").json()["item_trust"] == "pending_review"
    assert decide(c, body["task_id"], "approve").json()["item_trust"] == "verified"
    words = learner(engine).get("/v1/lexicon", params={"q": "placeholder"}).json()["items"]
    assert body["lexeme_id"] in {w["id"] for w in words}


@db_only
def test_suggest_validates_normalises_and_detects_duplicates(engine: Engine, db: Session) -> None:
    a = as_user(engine, db, "a@example.com", "sw")
    for bad in ({"gloss_en": ""}, {"pos": "adverb"}, {"text": "   "}, {"register": "rude"}):
        res = suggest(a, **bad)
        assert (res.status_code, res.json()["error"]["code"]) == (400, "validation_error"), bad

    nfd = unicodedata.normalize("NFD", "[ĩ placeholder]")
    res = suggest(a, text=nfd).json()
    assert res["lexeme_id"] == "sw.i_placeholder"
    db.expire_all()
    stored = db.get(Lexeme, res["lexeme_id"])
    assert stored is not None and stored.text == unicodedata.normalize("NFC", nfd)

    dup = suggest(a, text="ASANTE")  # same word as sw.asante, any case
    assert dup.status_code == 409
    assert (dup.json()["error"]["code"], dup.json()["error"]["lexeme_id"]) == (
        "duplicate_lexeme", WORD,
    )  # fmt: skip
    assert suggest(a, text="[placeholder]").json()["lexeme_id"] == "sw.placeholder"
    # A different word whose id would collide gets a suffix.
    assert suggest(a, text="[Placeholder]?").json()["lexeme_id"] == "sw.placeholder_2"


@db_only
def test_only_reviewers_of_the_language_can_suggest(engine: Engine, db: Session) -> None:
    ki = as_user(engine, db, "ki@example.com", "ki")
    plain = as_user(engine, db, "learner@example.com")
    res = suggest(ki)
    assert (res.status_code, res.json()["error"]["code"]) == (403, "language_not_assigned")
    res = suggest(plain)
    assert (res.status_code, res.json()["error"]["code"]) == (403, "forbidden_role")
    sw = as_user(engine, db, "sw@example.com", "sw")
    res = suggest(sw, dialect="kipsigis")
    assert (res.status_code, res.json()["error"]["code"]) == (403, "language_not_assigned")


@db_only
def test_suggested_words_are_exported_and_reload_cleanly(
    engine: Engine, db: Session, tmp_path: Path
) -> None:
    a = as_user(engine, db, "a@example.com", "sw")
    kept = suggest(a, text="[placeholder]").json()["lexeme_id"]
    gone = suggest(a, text="[other placeholder]").json()
    b = as_user(engine, db, "b@example.com", "sw")
    decide(b, gone["task_id"], "reject", reasons=["wrong_word"])
    db.expire_all()

    root = copy_content(tmp_path)
    out = export_content(db, root)
    assert out.lexemes_added == [kept]
    lines = lexicon_lines(root, "sw")
    entry = lines[-1]
    assert entry == {
        "id": kept,
        "lang": "sw",
        "text": "[placeholder]",
        "gloss_en": "a placeholder",
        "dialect": "standard",
        "register": "neutral",
        "sources": ["contributor"],
        "trust": "pending_review",
    }
    assert gone["lexeme_id"] not in {r["id"] for r in lines}  # rejected suggestions stay out
    again = load_content(db, root)
    db.commit()
    assert again.changed == 0, again.summary()
    assert export_content(db, root).lexemes_added == []  # appended once


@db_only
def test_the_desk_cant_revoke_a_word(db: Session) -> None:
    task_id = make_pending(db, WORD)
    task = db.get(ReviewTask, task_id)
    assert task is not None
    with pytest.raises(DecisionError, match=r"tamka\.trust\.revoke"):
        service_decide(db, task, task.id, DecisionKind.revoke, None, [], None)


# ───────────── owner decisions 2026-11-23 ─────────────


@db_only
def test_a_lead_may_approve_their_own_suggestion(engine: Engine, db: Session) -> None:
    """ "Suggester can't review their own word: keep, except a lead." Non-leads: unchanged."""
    lead = as_user(engine, db, "lead@example.com", "sw", lead=True)
    other = as_user(engine, db, "other@example.com", "sw")
    mine = suggest(lead, text="[placeholder]").json()
    theirs = suggest(other, text="[other placeholder]").json()
    assert mine["task_id"] in queue_ids(lead)  # a lead's own suggestion stays in their queue
    assert theirs["task_id"] not in queue_ids(other)  # a non-lead's doesn't
    own = decide(other, theirs["task_id"], "approve")
    assert (own.status_code, own.json()["error"]["code"]) == (403, "own_suggestion")

    res = decide(lead, mine["task_id"], "approve").json()
    assert (res["item_trust"], res["approvals"], res["task_status"]) == ("verified", 2, "resolved")
    db.expire_all()
    lexeme = db.get(Lexeme, mine["lexeme_id"])
    assert lexeme is not None and len(lexeme.reviewed_by) == 1


def trust_of(db: Session, item_ids: set[str]) -> set[TrustStatus]:
    db.expire_all()
    return {row.trust for i in item_ids if (row := db.get(Item, i)) is not None}


@db_only
def test_a_spelling_correction_sends_the_words_verified_items_back_to_review(
    engine: Engine, db: Session, tmp_path: Path
) -> None:
    a = as_user(engine, db, "a@example.com", "sw")
    b = as_user(engine, db, "b@example.com", "sw")
    verified = {"sw.u01.l01.i03", "sw.u01.l01.i08", "sw.u01.l01.i09"}
    assert items_of(db, WORD) == verified and trust_of(db, verified) == {TrustStatus.verified}
    # A learner report on one of them opened a task: it must not be doubled.
    reported = "sw.u01.l01.i03"
    item = db.get(Item, reported)
    reporter = User(email="learner@example.com")
    db.add(reporter)
    db.flush()
    assert item is not None
    report, report_task, _ = file_report(db, item, "user_id", reporter.id, "spelling", None)
    report_id, report_task_id = report.id, report_task.id
    db.commit()

    # A meaning-only correction leaves the items alone.
    task_id = make_pending(db, WORD)
    res = decide(a, task_id, "edit", correction={"gloss_en": "thank you [corrected]"}).json()
    assert decide(b, res["new_task_id"], "approve").json()["item_trust"] == "verified"
    assert trust_of(db, verified) == {TrustStatus.verified}

    # A spelling correction sends every verified item that uses the word back to review.
    task_id = make_pending(db, WORD)
    res = decide(a, task_id, "edit", correction={"text": "[Asante corrected]"}).json()
    assert res["item_trust"] == "pending_review"
    assert trust_of(db, verified) == {TrustStatus.pending_review}
    reason = "word spelling changed: Asante → [Asante corrected]"
    for item_id in verified:
        row = db.get(Item, item_id)
        assert row is not None and (row.reviewed_by, row.revision) == ([], 1)  # text unchanged
        tasks = db.scalars(select(ReviewTask).where(ReviewTask.item_id == item_id)).all()
        open_ = [t for t in tasks if t.status == "open"]
        assert len(open_) == 1 and open_[0].kind is TaskKind.revision  # one open task per item
        revokes = db.scalars(
            select(ReviewDecision)
            .join(ReviewTask, ReviewTask.id == ReviewDecision.task_id)
            .where(ReviewTask.item_id == item_id, ReviewDecision.decision == DecisionKind.revoke)
        ).all()
        assert [d.reasons for d in revokes] == [[reason]]
        # Nobody has decided the new task, so the editor can check the item too.
        assert str(open_[0].id) in queue_ids(a)
        history = a.get(f"/v1/reviewer/tasks/{open_[0].id}").json()["history"]
        logged = next(h for h in history if h["decision"] == "revoke")
        assert (logged["reviewer"], logged["reasons"]) == ("you", [reason])
    # The learner report moved to the item's new task and is still open.
    db.expire_all()
    moved = db.get(Report, report_id)
    old_task = db.get(ReviewTask, report_task_id)
    new_task = open_task(db, reported)
    assert moved is not None and old_task is not None and new_task is not None
    assert old_task.status == "resolved" and moved.resolved_at is None
    assert (moved.task_id, new_task.priority) == (new_task.id, old_task.priority)
    assert not verified & lesson_items(learner(engine))  # learners don't get them meanwhile

    # Export writes the items back as pending (no signature); loading it changes nothing.
    root = copy_content(tmp_path)
    out = export_content(db, root)
    assert verified <= set(out.items)
    entries = {
        i["id"]: i
        for path in root.glob("sw/unit-*.json")
        for lesson in json.loads(path.read_text(encoding="utf-8"))["lessons"]
        for i in lesson["items"]
    }
    for item_id in verified:
        assert entries[item_id]["trust"] == "pending_review"
        assert "reviewed_by" not in entries[item_id]
    again = load_content(db, root)
    db.commit()
    assert again.changed == 0, again.summary()
    assert trust_of(db, verified) == {TrustStatus.pending_review}
