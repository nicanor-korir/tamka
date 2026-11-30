"""R-14: a lead signs off one lesson on one screen. Lead-only; each item is its own decision by the
lead through the desk's code path (signature, revision pin, lead weight); the word gate keeps an
approved item out of lessons while one of its words is unverified; a stale page is refused; a
retry changes nothing. Runs on the frozen fixture content (Kiswahili unit 2 has pending items)."""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select, update
from sqlalchemy.orm import Session

from tamka.admin.__main__ import grant
from tamka.auth.session import Learner, encode_session
from tamka.core.settings import Settings
from tamka.models import Item, Lexeme, ReviewDecision, ReviewTask, TrustStatus, User
from tamka.storage import InMemoryObjectStore
from tamka.trust.api import signoff_limiter
from tamka.trust.signoff import lesson_etag
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.test_lessons_api import SECRET, make_client

pytestmark = pytest.mark.usefixtures("require_db")
LESSON = "sw.u02.l02"


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_signoff_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_signoff", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture(autouse=True)
def _limits() -> None:
    signoff_limiter.reset()


def user(
    engine: Engine, email: str, *roles: tuple[str, str | None, bool]
) -> tuple[TestClient, uuid.UUID]:
    """A signed-in client; `roles` are (role, lang, lead) grants made like the admin CLI."""
    with Session(engine) as db:
        for role, lang, lead in roles:
            grant(db, email, role, lang, "standard", lead=lead)
        if db.scalar(select(User).where(User.email == email)) is None:
            db.add(User(email=email))
        db.commit()
        found = db.scalar(select(User).where(User.email == email))
        assert found is not None
        user_id = found.id
    c = make_client(engine, InMemoryObjectStore(), pending=False)
    c.cookies.set(
        "tamka_session", encode_session(Learner("user", user_id), Settings(session_secret=SECRET))
    )
    c.cookies.set("tamka_csrf", "csrf-token")
    c.headers["X-CSRF-Token"] = "csrf-token"
    return c, user_id


def lead(engine: Engine, email: str = "lead@example.com") -> tuple[TestClient, uuid.UUID]:
    return user(engine, email, ("reviewer", "sw", True))


def lesson(c: TestClient, lesson_id: str = LESSON) -> dict[str, Any]:
    res = c.get(f"/v1/reviewer/lessons/{lesson_id}")
    assert res.status_code == 200, res.text
    body: dict[str, Any] = res.json()
    return body


def waiting(page: dict[str, Any]) -> list[str]:
    return [i["item"]["id"] for i in page["items"] if i["task_id"] and not i["decided_by_you"]]


def sign(c: TestClient, body: dict[str, Any], lesson_id: str = LESSON) -> Any:
    return c.post(f"/v1/reviewer/lessons/{lesson_id}/signoff", json=body)


def served(engine: Engine, lesson_id: str = LESSON) -> set[str]:
    guest = make_client(engine, InMemoryObjectStore(), pending=False)
    guest.post("/v1/session/guest")
    return {i["id"] for i in guest.get(f"/v1/lessons/{lesson_id}").json()["items"]}


def code(res: Any) -> tuple[int, str]:
    return res.status_code, res.json()["error"]["code"]


# ───────────── who may ─────────────


def test_sign_off_is_for_leads_of_the_language(engine: Engine) -> None:
    reviewer, _ = user(engine, "rev@example.com", ("reviewer", "sw", False))
    admin, _ = user(engine, "admin@example.com", ("admin", None, False), ("reviewer", "sw", False))
    ki_lead, _ = user(engine, "ki-lead@example.com", ("reviewer", "ki", True))
    body = {"etag": "x", "approve": []}
    for c in (reviewer, admin):
        assert code(c.get("/v1/reviewer/lessons")) == (403, "lead_only")
        assert code(c.get("/v1/reviewer/lessons?lang=sw")) == (403, "lead_only")
        assert code(c.get(f"/v1/reviewer/lessons/{LESSON}")) == (403, "lead_only")
        assert code(sign(c, body)) == (403, "lead_only")
    # A Gĩkũyũ lead: not their language at all.
    assert code(ki_lead.get("/v1/reviewer/lessons?lang=sw")) == (403, "language_not_assigned")
    assert code(ki_lead.get(f"/v1/reviewer/lessons/{LESSON}")) == (403, "language_not_assigned")
    assert code(sign(ki_lead, body)) == (403, "language_not_assigned")
    sw_lead, _ = lead(engine)
    assert code(sw_lead.get("/v1/reviewer/lessons/sw.u99.l99")) == (404, "lesson_not_found")
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(ReviewDecision)) == 0


def test_the_list_counts_items_per_lesson(engine: Engine) -> None:
    c, _ = lead(engine)
    res = c.get("/v1/reviewer/lessons")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["lang"] == "sw" and body["leads"] == ["sw"]
    lessons = {lsn["id"]: lsn for u in body["units"] for lsn in u["lessons"]}
    assert [u["position"] for u in body["units"]] == sorted(u["position"] for u in body["units"])
    with Session(engine) as db:
        items = db.scalars(select(Item).where(Item.lesson_id.like("sw.%"))).all()
    for lesson_id, row in lessons.items():
        mine = [i for i in items if i.lesson_id == lesson_id]
        assert row["items"] == len(mine)
        assert row["verified"] == sum(i.trust is TrustStatus.verified for i in mine)
        assert row["pending"] == sum(
            i.trust not in (TrustStatus.verified, TrustStatus.rejected) for i in mine
        )
        assert row["signed"] == (row["pending"] == 0 and row["items"] > 0)
    assert lessons[LESSON]["pending"] > 0 and not lessons[LESSON]["signed"]
    assert body["lessons"] == len(lessons)
    assert body["signed"] == sum(lsn["signed"] for lsn in lessons.values())


# ───────────── the sign-off ─────────────


def test_one_request_one_decision_per_item_with_the_leads_signature(engine: Engine) -> None:
    c, lead_id = lead(engine)
    page = lesson(c)
    assert page["lang"] == "sw" and page["items"]
    ids = waiting(page)
    assert len(ids) >= 3
    drop, keep = ids[0], ids[1:]
    for entry in page["items"]:
        assert entry["words"], entry["item"]["id"]  # every item shows its words, with trust
        assert {"id", "text", "gloss_en", "trust", "task_id"} <= set(entry["words"][0])
    res = sign(
        c,
        {
            "etag": page["etag"],
            "approve": keep,
            "reject": [{"item_id": drop, "reasons": ["unnatural"], "note": "  Too formal.  "}],
        },
    )
    assert res.status_code == 200, res.text
    out = res.json()
    assert (out["verified"], out["rejected"], out["unchanged"], out["blocked"]) == (
        len(keep),
        1,
        0,
        0,
    )
    outcomes = {r["item_id"]: r["outcome"] for r in out["results"]}
    assert outcomes == {drop: "rejected", **dict.fromkeys(keep, "verified")}
    with Session(engine) as db:
        items = {i.id: i for i in db.scalars(select(Item).where(Item.id.in_(ids)))}
        for item_id in keep:
            assert items[item_id].trust is TrustStatus.verified
            assert items[item_id].reviewed_by == [f"user:{lead_id}"]
        assert items[drop].trust is TrustStatus.rejected
        decisions = db.execute(
            select(ReviewTask.item_id, ReviewDecision)
            .join(ReviewTask, ReviewTask.id == ReviewDecision.task_id)
            .where(ReviewTask.item_id.in_(ids))
        ).all()
        assert sorted(str(i) for i, _ in decisions) == sorted(ids)  # one decision per item
        for task_item, d in decisions:
            item_id = str(task_item)
            assert d.reviewer_id == lead_id
            assert d.item_revision == items[item_id].revision
            if item_id == drop:
                assert (d.decision.value, d.reasons, d.correction) == (
                    "reject",
                    ["unnatural"],
                    {"note": "Too formal."},
                )
            else:
                assert (d.decision.value, d.reasons, d.correction) == ("approve", [], None)
        open_left = db.scalar(
            select(func.count())
            .select_from(ReviewTask)
            .where(ReviewTask.item_id.in_(ids), ReviewTask.status == "open")
        )
        assert open_left == 0
    learner = served(engine)
    assert set(keep) <= learner and drop not in learner
    summary = {
        lsn["id"]: lsn
        for u in c.get("/v1/reviewer/lessons").json()["units"]
        for lsn in u["lessons"]
    }
    assert summary[LESSON]["signed"] and summary[LESSON]["rejected"] == 1


def test_a_retry_changes_nothing(engine: Engine) -> None:
    c, _ = lead(engine)
    page = lesson(c)
    ids = waiting(page)
    body = {
        "etag": page["etag"],
        "approve": ids[1:],
        "reject": [{"item_id": ids[0], "reasons": ["spelling"]}],
    }
    assert sign(c, body).status_code == 200
    with Session(engine) as db:
        before = db.scalar(select(func.count()).select_from(ReviewDecision))
    again = sign(c, body)
    assert again.status_code == 200, again.text
    out = again.json()
    assert (out["verified"], out["rejected"], out["unchanged"]) == (0, 0, len(ids))
    outcomes = {r["item_id"]: r["outcome"] for r in out["results"]}
    assert outcomes == {ids[0]: "already_rejected", **dict.fromkeys(ids[1:], "already_verified")}
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(ReviewDecision)) == before
    assert lesson(c)["etag"] == page["etag"]  # trust isn't part of the etag


def test_a_stale_page_is_refused_whole(engine: Engine) -> None:
    c, lead_id = lead(engine)
    page = lesson(c)
    ids = waiting(page)
    # Another reviewer corrects an item's explanation on the desk: a new revision.
    other, _ = user(engine, "other@example.com", ("reviewer", "sw", False))
    task_id = next(i["task_id"] for i in page["items"] if i["item"]["id"] == ids[0])
    fix = other.post(
        f"/v1/reviewer/tasks/{task_id}/decision",
        json={"decision": "edit", "correction": {"explanation": "[test explanation]"}},
    )
    assert fix.status_code == 200, fix.text
    res = sign(c, {"etag": page["etag"], "approve": ids})
    assert code(res) == (409, "stale_lesson")
    assert "Reload" in res.json()["error"]["message"]
    with Session(engine) as db:
        mine = db.scalar(
            select(func.count())
            .select_from(ReviewDecision)
            .where(ReviewDecision.reviewer_id == lead_id)
        )
        assert mine == 0
    fresh = lesson(c)
    assert fresh["etag"] != page["etag"]
    assert sign(c, {"etag": fresh["etag"], "approve": waiting(fresh)}).status_code == 200


def test_the_word_gate_keeps_approved_items_out(engine: Engine) -> None:
    c, _ = lead(engine)
    page = lesson(c)
    ids = waiting(page)
    word_of = {i["item"]["id"]: i["words"] for i in page["items"]}
    target = ids[0]
    word = word_of[target][0]["id"]
    with Session(engine) as db:
        db.execute(update(Lexeme).where(Lexeme.id == word).values(trust=TrustStatus.pending_review))
        db.commit()
    blocked = {i for i in ids if any(w["id"] == word for w in word_of[i])}
    page = lesson(c)
    assert {w["trust"] for i in page["items"] for w in i["words"] if w["id"] == word} == {
        "pending_review"
    }
    res = sign(c, {"etag": page["etag"], "approve": ids})
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["blocked"] == len(blocked)
    for r in out["results"]:
        if r["item_id"] in blocked:
            assert r["outcome"] == "verified"  # the lead's decision is recorded…
            assert [b["lexeme_id"] for b in r["blocked_by"]] == [word]  # …but a word blocks it
        else:
            assert r["blocked_by"] == []
    learner = served(engine)
    assert not blocked & learner  # rule 1: never served while the word is unverified
    assert set(ids) - blocked <= learner


def test_the_request_must_name_every_waiting_item_once(engine: Engine) -> None:
    c, _ = lead(engine)
    page = lesson(c)
    ids = waiting(page)
    etag = page["etag"]
    assert code(sign(c, {"etag": etag, "approve": ids[1:]})) == (400, "incomplete_signoff")
    assert code(sign(c, {"etag": etag, "approve": [*ids, "sw.u01.l01.i01"]})) == (
        400,
        "validation_error",
    )
    dup = {"etag": etag, "approve": ids, "reject": [{"item_id": ids[0], "reasons": ["unnatural"]}]}
    assert code(sign(c, dup)) == (400, "validation_error")
    no_reason = {"etag": etag, "approve": ids[1:], "reject": [{"item_id": ids[0], "reasons": []}]}
    assert code(sign(c, no_reason)) == (400, "validation_error")
    too_many = {"etag": etag, "approve": [f"x{n}" for n in range(51)]}
    assert code(sign(c, too_many)) == (400, "validation_error")
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(ReviewDecision)) == 0


def test_sign_offs_are_rate_limited(engine: Engine) -> None:
    c, _ = lead(engine)
    page = lesson(c)
    signoff_limiter.limit = 1
    try:
        assert code(sign(c, {"etag": "stale", "approve": []})) == (409, "stale_lesson")
        assert code(sign(c, {"etag": page["etag"], "approve": []})) == (429, "rate_limited")
    finally:
        signoff_limiter.limit = 120


def test_the_etag_ignores_order_and_trust() -> None:
    a = Item(id="a", revision=1, content_hash="h1", trust=TrustStatus.pending_review)
    b = Item(id="b", revision=2, content_hash="h2", trust=TrustStatus.pending_review)
    w = Lexeme(id="w", revision=1, trust=TrustStatus.verified)
    words = {"a": [w]}
    tag = lesson_etag([a, b], words)
    assert lesson_etag([b, a], words) == tag
    a.trust = TrustStatus.verified
    assert lesson_etag([a, b], words) == tag
    w.revision = 2
    assert lesson_etag([a, b], words) != tag
