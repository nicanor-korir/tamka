"""M5-02..04: roles, the reviewer queue and decisions, reports and notes, loader tasks."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.orm import Session

from tamka.admin.__main__ import grant, listing, revoke
from tamka.auth.session import Learner, encode_session
from tamka.content.load import load_content
from tamka.core.settings import Settings
from tamka.models import (
    Item,
    ItemRevision,
    Report,
    ReviewDecision,
    ReviewTask,
    TaskKind,
    TrustStatus,
    User,
)
from tamka.storage import InMemoryObjectStore
from tamka.trust.api import report_limiter
from tamka.trust.service import ensure_task
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.test_lessons_api import SECRET, make_client

pytestmark = pytest.mark.usefixtures("require_db")
CONTENT = FIXTURE_CONTENT


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_trust_tpl", CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    """A fresh copy of the loaded database per test: decisions change content state."""
    with scratch_database("tamka_test_trust", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture(autouse=True)
def _limits() -> None:
    report_limiter.reset()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def client(engine: Engine, pending: bool = False) -> TestClient:
    return make_client(engine, InMemoryObjectStore(), pending=pending)


def as_user(engine: Engine, db: Session, email: str, **roles: Any) -> TestClient:
    """A client signed in as `email`, granted roles via the admin CLI functions."""
    for role, langs in roles.items():
        for lang in langs or [None]:
            lang_code, _, dialect = (lang or "").partition("/")
            grant(db, email, role, lang_code or None, dialect or "standard")
    if not roles:
        db.add(User(email=email))
    db.commit()
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    c = client(engine)
    c.cookies.set(
        "tamka_session", encode_session(Learner("user", user.id), Settings(session_secret=SECRET))
    )
    c.cookies.set("tamka_csrf", "csrf-token")
    c.headers["X-CSRF-Token"] = "csrf-token"
    return c


def as_guest(engine: Engine) -> TestClient:
    c = client(engine)
    c.post("/v1/session/guest")
    c.headers["X-CSRF-Token"] = c.cookies["tamka_csrf"]
    return c


def pending_items(db: Session) -> list[Item]:
    return list(
        db.scalars(select(Item).where(Item.trust == TrustStatus.pending_review).order_by(Item.id))
    )


def decide(c: TestClient, task_id: str, decision: str, **kw: Any) -> Any:
    return c.post(f"/v1/reviewer/tasks/{task_id}/decision", json={"decision": decision, **kw})


def queue(c: TestClient, **params: Any) -> Any:
    return c.get("/v1/reviewer/queue", params=params)


# ───────────── loader tasks ─────────────


def test_loader_opens_a_task_per_pending_item_once(engine: Engine, db: Session) -> None:
    pending = pending_items(db)
    assert pending, "sw unit 2 has pending items"
    tasks = db.scalars(select(ReviewTask).where(ReviewTask.status == "open")).all()
    assert sorted(t.item_id or "" for t in tasks) == [i.id for i in pending]
    assert {t.kind.value for t in tasks} == {"new_content"} and {t.lang for t in tasks} == {"sw"}
    report = load_content(db, CONTENT)
    db.commit()
    assert report.tasks_opened == [] and report.changed == 0


# ───────────── roles (M5-02) ─────────────


def test_reviewer_endpoints_are_403_for_learners(engine: Engine, db: Session) -> None:
    guest = as_guest(engine)
    plain = as_user(engine, db, "learner@example.com")
    for c in (guest, plain):
        res = queue(c)
        assert (res.status_code, res.json()["error"]["code"]) == (403, "forbidden_role")
    task = db.scalars(select(ReviewTask)).first()
    assert task is not None
    assert decide(guest, str(task.id), "approve").status_code == 403


def test_reviewers_only_see_their_languages(engine: Engine, db: Session) -> None:
    ki = as_user(engine, db, "ki@example.com", reviewer=["ki"])
    sw = as_user(engine, db, "sw@example.com", reviewer=["sw"])
    assert queue(ki).json()["tasks"] == []
    res = queue(ki, lang="sw")
    assert (res.status_code, res.json()["error"]["code"]) == (403, "language_not_assigned")
    tasks = queue(sw).json()["tasks"]
    assert len(tasks) == len(pending_items(db)) and {t["lang"] for t in tasks} == {"sw"}
    one = tasks[0]["id"]
    assert ki.get(f"/v1/reviewer/tasks/{one}").json()["error"]["code"] == "language_not_assigned"
    assert decide(ki, one, "approve").status_code == 403


def test_admin_cli_grant_list_revoke(db: Session) -> None:
    assert "granted reviewer" in grant(db, "Wanjiru@Example.com", "reviewer", "ki", "standard")
    grant(db, "wanjiru@example.com", "reviewer", "kln-nandi", "nandi")
    grant(db, "boss@example.com", "admin", None, "standard")
    db.commit()
    lines = listing(db)
    assert "wanjiru@example.com: reviewer [ki/standard, kln-nandi/nandi]" in lines
    assert "boss@example.com: admin" in lines
    revoke(db, "wanjiru@example.com", "reviewer", "ki", None)
    db.commit()
    assert "wanjiru@example.com: reviewer [kln-nandi/nandi]" in listing(db)
    with pytest.raises(SystemExit, match="--lang"):
        grant(db, "x@example.com", "reviewer", None, "standard")


# ───────────── decisions (M5-03) ─────────────


def test_two_approvals_verify_and_the_item_reaches_lessons(engine: Engine, db: Session) -> None:
    a = as_user(engine, db, "a@example.com", reviewer=["sw"])
    b = as_user(engine, db, "b@example.com", reviewer=["sw"])
    task = queue(a).json()["tasks"][0]
    item_id = task["item_id"]
    lesson = item_id.rsplit(".", 1)[0]
    learner = client(engine)
    assert item_id not in {i["id"] for i in learner.get(f"/v1/lessons/{lesson}").json()["items"]}

    first = decide(a, task["id"], "approve", dialect="standard").json()
    assert (first["item_trust"], first["approvals"], first["approvals_needed"]) == (
        "pending_review", 1, 2,
    )  # fmt: skip
    again = decide(a, task["id"], "approve")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_decided")
    assert task["id"] not in {t["id"] for t in queue(a).json()["tasks"]}  # out of A's queue

    second = decide(b, task["id"], "approve").json()
    assert (second["item_trust"], second["task_status"]) == ("verified", "resolved")
    db.expire_all()
    item = db.get(Item, item_id)
    assert item is not None and len(item.reviewed_by) == 2
    assert item_id in {i["id"] for i in learner.get(f"/v1/lessons/{lesson}").json()["items"]}


def test_checked_by_counts_the_signers_never_names(engine: Engine, db: Session) -> None:
    a = as_user(engine, db, "a@example.com", reviewer=["sw"])
    b = as_user(engine, db, "b@example.com", reviewer=["sw"])
    task = queue(a).json()["tasks"][0]
    item_id, lesson = task["item_id"], task["item_id"].rsplit(".", 1)[0]
    assert a.get(f"/v1/reviewer/tasks/{task['id']}").json()["item"]["checked_by"] is None

    decide(a, task["id"], "approve")
    decide(b, task["id"], "approve")
    signed = {"count": 2, "lang": "sw", "lang_name": "Kiswahili"}
    detail = a.get(f"/v1/reviewer/tasks/{task['id']}").json()
    assert detail["item"]["checked_by"] == signed
    items = {i["id"]: i for i in client(engine).get(f"/v1/lessons/{lesson}").json()["items"]}
    assert items[item_id]["checked_by"] == signed
    assert "example.com" not in str(items[item_id]) and "user:" not in str(items[item_id])
    # Verified items that nobody signed (none recorded) say nothing about who checked them.
    db.expire_all()
    unsigned = [i for i in items.values() if not (db.get(Item, i["id"]) or Item()).reviewed_by]
    assert all("checked_by" not in i for i in unsigned)


def test_edit_creates_a_revision_and_needs_another_approval(engine: Engine, db: Session) -> None:
    a = as_user(engine, db, "a@example.com", reviewer=["sw"])
    b = as_user(engine, db, "b@example.com", reviewer=["sw"])
    tasks = queue(a).json()["tasks"]
    task = next(t for t in tasks if t["item_type"] in ("choose_meaning", "choose_target"))
    detail = a.get(f"/v1/reviewer/tasks/{task['id']}").json()
    assert set(detail) == {
        "task", "item", "lexeme", "used_by", "lexemes", "provenance", "checks", "history",
        "reports", "dialects", "voice",
    }  # fmt: skip
    assert detail["lexeme"] is None and detail["used_by"] == []
    item = detail["item"]
    assert "answer" in item and detail["dialects"] == ["standard"]
    fixed = {"explanation": (item["explanation"] or "") + " Corrected by a reviewer."}
    res = decide(a, task["id"], "edit", correction=fixed, dialect="standard").json()
    assert (res["item_trust"], res["item_revision"], res["approvals"]) == ("pending_review", 2, 1)
    assert res["new_task_id"]
    revs = db.scalars(
        select(ItemRevision.revision).where(ItemRevision.item_id == task["item_id"])
    ).all()
    assert sorted(revs) == [1, 2]
    new_tasks = queue(b).json()["tasks"]
    assert res["new_task_id"] in {t["id"] for t in new_tasks}
    assert res["new_task_id"] not in {t["id"] for t in queue(a).json()["tasks"]}
    done = decide(b, res["new_task_id"], "approve").json()
    assert (done["item_trust"], done["item_revision"]) == ("verified", 2)
    db.expire_all()
    stored = db.get(Item, task["item_id"])
    assert stored is not None and stored.explanation == fixed["explanation"]

    # The loader doesn't revert the correction from the older JSON.
    report = load_content(db, CONTENT)
    db.commit()
    db.expire_all()
    assert task["item_id"] in report.behind
    stored = db.get(Item, task["item_id"])
    assert stored is not None and (stored.revision, stored.trust) == (2, TrustStatus.verified)


def test_bad_corrections_are_refused(engine: Engine, db: Session) -> None:
    a = as_user(engine, db, "a@example.com", reviewer=["sw"])
    task = queue(a).json()["tasks"][0]
    assert decide(a, task["id"], "edit").json()["error"]["code"] == "invalid_correction"
    res = decide(a, task["id"], "edit", correction={"lexemes": ["sw.x"]})
    assert res.json()["error"]["code"] == "invalid_correction"
    res = decide(a, task["id"], "edit", correction={"answer": {"nonsense": True}})
    assert res.json()["error"]["code"] == "invalid_correction"


def test_reject_needs_a_reason_and_removes_the_item(engine: Engine, db: Session) -> None:
    a = as_user(engine, db, "a@example.com", reviewer=["sw"])
    task = queue(a).json()["tasks"][0]
    assert decide(a, task["id"], "reject").status_code == 400
    res = decide(a, task["id"], "reject", reasons=["unnatural"]).json()
    assert (res["item_trust"], res["task_status"]) == ("rejected", "resolved")
    dev = client(engine, pending=True)  # even with pending content on, rejected never shows
    lesson = task["item_id"].rsplit(".", 1)[0]
    assert task["item_id"] not in {
        i["id"] for i in dev.get(f"/v1/lessons/{lesson}").json()["items"]
    }


def test_agreement_grammar_is_for_reviewers_only(engine: Engine, db: Session) -> None:
    """M8-06: reviewers can reject for agreement/grammar; a learner report can't use it."""
    a = as_user(engine, db, "a@example.com", reviewer=["sw"])
    task = queue(a).json()["tasks"][0]
    res = decide(a, task["id"], "reject", reasons=["agreement_grammar"])
    assert res.status_code == 200 and res.json()["item_trust"] == "rejected"
    decision = db.scalars(select(ReviewDecision).order_by(ReviewDecision.created_at.desc())).first()
    assert decision is not None and decision.reasons == ["agreement_grammar"]
    verified = db.scalars(select(Item).where(Item.lesson_id == "sw.u01.l01")).first()
    assert verified is not None
    res = report(as_guest(engine), verified.id, "agreement_grammar")
    assert (res.status_code, res.json()["error"]["code"]) == (400, "validation_error")
    assert db.scalar(select(func.count()).select_from(Report)) == 0


def test_skip_keeps_the_task_for_others(engine: Engine, db: Session) -> None:
    a = as_user(engine, db, "a@example.com", reviewer=["sw"])
    b = as_user(engine, db, "b@example.com", reviewer=["sw"])
    task = queue(a).json()["tasks"][0]
    res = decide(a, task["id"], "skip").json()
    assert (res["task_status"], res["item_trust"]) == ("open", "pending_review")
    assert task["id"] not in {t["id"] for t in queue(a).json()["tasks"]}
    assert task["id"] in {t["id"] for t in queue(b).json()["tasks"]}


def test_owner_seeded_content_needs_one_approval(engine: Engine, db: Session) -> None:
    """Nandi seeds list the owner as their source, so one approval verifies them."""
    nandi = db.scalars(select(Item).where(Item.lesson_id == "kln-nandi.u01.l02")).first()
    assert nandi is not None
    nandi.trust = TrustStatus.pending_review  # e.g. pulled by reports
    ensure_task(db, nandi, TaskKind.learner_report)
    db.commit()
    r = as_user(engine, db, "nandi@example.com", reviewer=["kln-nandi/nandi"])
    task = next(t for t in queue(r).json()["tasks"] if t["item_id"] == nandi.id)
    assert task["approvals_needed"] == 1
    assert decide(r, task["id"], "approve", dialect="nandi").json()["item_trust"] == "verified"


def test_dialect_must_be_assigned(engine: Engine, db: Session) -> None:
    a = as_user(engine, db, "a@example.com", reviewer=["sw"])
    task = queue(a).json()["tasks"][0]
    res = decide(a, task["id"], "approve", dialect="kipsigis")
    assert (res.status_code, res.json()["error"]["code"]) == (403, "language_not_assigned")


# ───────────── reports (M5-04) ─────────────


def report(c: TestClient, item_id: str, reason: str = "spelling") -> Any:
    return c.post("/v1/reports", json={"item_id": item_id, "reason": reason, "details": "x"})


def test_a_report_goes_to_the_top_of_the_queue(engine: Engine, db: Session) -> None:
    verified = db.scalars(select(Item).where(Item.lesson_id == "sw.u01.l01")).first()
    assert verified is not None
    res = report(as_guest(engine), verified.id)
    assert res.status_code == 201
    r = as_user(engine, db, "sw@example.com", reviewer=["sw"])
    top = queue(r).json()["tasks"][0]
    assert (top["item_id"], top["kind"], top["priority"], top["reports"]) == (
        verified.id, "learner_report", 10, 1,
    )  # fmt: skip
    detail = r.get(f"/v1/reviewer/tasks/{top['id']}").json()
    assert detail["reports"][0]["reason"] == "spelling"


def test_report_on_a_pending_item_attaches_to_its_task(engine: Engine, db: Session) -> None:
    item = pending_items(db)[0]
    before = db.scalar(select(func.count()).select_from(ReviewTask))
    report(as_guest(engine), item.id)
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(ReviewTask)) == before
    task = db.scalar(select(ReviewTask).where(ReviewTask.item_id == item.id))
    assert task is not None and task.priority == 10


def test_three_reporters_pull_a_verified_item(engine: Engine, db: Session) -> None:
    item = db.scalars(select(Item).where(Item.lesson_id == "sw.u01.l01")).first()
    assert item is not None
    same = as_guest(engine)
    for _ in range(3):
        report(same, item.id)
    db.expire_all()
    still = db.get(Item, item.id)
    assert still is not None and still.trust is TrustStatus.verified  # one person isn't enough
    report(as_guest(engine), item.id)
    report(as_guest(engine), item.id)
    db.expire_all()
    pulled = db.get(Item, item.id)
    assert pulled is not None and pulled.trust is TrustStatus.pending_review
    lesson = client(engine).get(f"/v1/lessons/{item.lesson_id}").json()
    assert item.id not in {i["id"] for i in lesson["items"]}


def test_reporter_gets_a_note_when_resolved(engine: Engine, db: Session) -> None:
    item = db.scalars(select(Item).where(Item.lesson_id == "sw.u01.l01")).first()
    assert item is not None
    learner = as_guest(engine)
    task_id = report(learner, item.id).json()["task_id"]
    assert learner.get("/v1/notifications").json() == {"notifications": []}
    a = as_user(engine, db, "a@example.com", reviewer=["sw"])
    b = as_user(engine, db, "b@example.com", reviewer=["sw"])
    decide(a, task_id, "approve")
    decide(b, task_id, "approve")
    notes = learner.get("/v1/notifications").json()["notifications"]
    assert len(notes) == 1 and notes[0]["resolution"] == "kept" and notes[0]["item_id"] == item.id
    assert learner.post("/v1/notifications/seen", json={"ids": [notes[0]["id"]]}).status_code == 204
    assert learner.get("/v1/notifications").json() == {"notifications": []}


def test_report_validation_and_rate_limit(engine: Engine, db: Session) -> None:
    learner = as_guest(engine)
    item = db.scalars(select(Item).where(Item.lesson_id == "sw.u01.l01")).first()
    assert item is not None
    assert report(learner, item.id, reason="bored").status_code == 400
    assert report(learner, "sw.u99.l01.i01").json()["error"]["code"] == "item_not_found"
    assert (
        client(engine).post("/v1/reports", json={"item_id": item.id, "reason": "audio"}).status_code
        == 401
    )
    # 20 attempts per learner per day; the unknown-item attempt above counted as one.
    for _ in range(19):
        assert report(learner, item.id).status_code == 201
    res = report(learner, item.id)
    assert (res.status_code, res.json()["error"]["code"]) == (429, "rate_limited")
    assert db.scalar(select(func.count()).select_from(Report)) == 19
