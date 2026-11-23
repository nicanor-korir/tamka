"""Owner review 2026-11-22: provenance origin everywhere, queue titles, lead reviewers."""

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from tamka.admin.__main__ import grant, listing, revoke
from tamka.models import Item, ReviewerLanguage, User
from tamka.trust.provenance import origin_of
from tests.dbutil import loaded_template, scratch_database
from tests.test_trust import CONTENT, as_user, client, decide, queue

pytestmark = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_provenance_tpl", CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    """A fresh copy of the loaded database per test (decisions change content state)."""
    with scratch_database("tamka_test_provenance", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


@pytest.mark.parametrize(
    ("sources", "provenance", "origin"),
    [
        ([["owner"]], None, "person"),
        ([["owner"], ["contributor"]], None, "person"),
        ([["seed-kit"]], None, "ai_assisted"),
        ([["owner"], ["seed-kit"]], None, "ai_assisted"),  # the worst case wins
        ([["owner"]], {"source": "gen"}, "ai_generated"),
        ([["ai"]], None, "ai_generated"),
        ([[]], None, "unknown"),
        ([], None, "unknown"),
        ([["owner"], []], None, "unknown"),  # one lexeme without a source
    ],
)
def test_origin_mapping(
    sources: list[list[str]], provenance: dict[str, Any] | None, origin: str
) -> None:
    assert origin_of(sources, provenance) == origin


def test_origin_in_lessons_reviewer_and_lexicon(engine: Engine, db: Session) -> None:
    learner = client(engine)
    sw = learner.get("/v1/lessons/sw.u01.l01").json()["items"]
    assert {i["origin"] for i in sw} == {"ai_assisted"}  # seed-kit, even though verified
    nandi = learner.get("/v1/lessons/kln-nandi.u01.l01").json()["items"]
    assert {i["origin"] for i in nandi} == {"person"}  # owner-authored
    words = {w["id"]: w for w in learner.get("/v1/lexicon", params={"q": "thank"}).json()["items"]}
    assert words["kln-nandi.kongoi"]["origin"] == "person"
    assert words["sw.asante"]["origin"] == "ai_assisted"

    r = as_user(engine, db, "sw@example.com", reviewer=["sw"])
    task = queue(r).json()["tasks"][0]
    assert task["origin"] == "ai_assisted"
    detail = r.get(f"/v1/reviewer/tasks/{task['id']}").json()
    assert detail["item"]["origin"] == "ai_assisted"
    assert {lx["origin"] for lx in detail["lexemes"]} == {"ai_assisted"}
    assert all(lx["trust"] in ("verified", "pending_review") for lx in detail["lexemes"])


def test_queue_titles_are_target_language_text(engine: Engine, db: Session) -> None:
    r = as_user(engine, db, "sw@example.com", reviewer=["sw"])
    tasks = queue(r).json()["tasks"]
    by_type: dict[str, dict[str, Any]] = {}
    for t in tasks:
        by_type.setdefault(t["item_type"], t)
    for kind, task in by_type.items():
        item = db.get(Item, task["item_id"])
        assert item is not None
        a, p = item.answer, item.prompt
        expected = {
            "choose_meaning": (
                p.get("text"),
                a["options"][a["correct"]] if "options" in a else None,
            ),
            "choose_target": (
                a["options"][a["correct"]] if "options" in a else None,
                p.get("text_en"),
            ),
            "listen_type": ((a.get("accepted") or [None])[0], p.get("hint_en")),
        }.get(kind)
        if kind == "match_pairs":
            assert task["title"] == "Match: " + ", ".join(left for left, _ in a["pairs"][:3])
        elif expected is not None:
            assert task["title"] == expected[0]
            if expected[1]:
                assert task["subtitle_en"] == expected[1]
        assert task["title_lang"] == "sw"


def test_one_lead_approval_counts_as_two(engine: Engine, db: Session) -> None:
    lead = as_user(engine, db, "lead@example.com", reviewer=["sw"])
    grant(db, "lead@example.com", "reviewer", "sw", "standard", lead=True)
    db.commit()
    body = queue(lead).json()
    assert body["leads"] == ["sw"]
    task = body["tasks"][0]
    res = decide(lead, task["id"], "approve").json()
    assert (res["item_trust"], res["approvals"], res["approvals_needed"]) == ("verified", 2, 2)


def test_lead_only_for_their_language(engine: Engine, db: Session) -> None:
    """A ki lead is an ordinary reviewer in sw."""
    both = as_user(engine, db, "both@example.com", reviewer=["sw", "ki"])
    grant(db, "both@example.com", "reviewer", "ki", "standard", lead=True)
    db.commit()
    task = queue(both, lang="sw").json()["tasks"][0]
    res = decide(both, task["id"], "approve").json()
    assert (res["item_trust"], res["approvals"]) == ("pending_review", 1)


def _mark_needs_lead(db: Session, item_id: str) -> None:
    item = db.get(Item, item_id)
    assert item is not None
    item.provenance = {**(item.provenance or {}), "source": "gen", "needs_lead": True}
    db.commit()


def test_needs_lead_item_waits_for_a_lead(engine: Engine, db: Session) -> None:
    """Owner 2026-11-23: a draft without back-translation (Nandi) needs a lead's approval."""
    a = as_user(engine, db, "a@example.com", reviewer=["sw"])
    b = as_user(engine, db, "b@example.com", reviewer=["sw"])
    lead = as_user(engine, db, "lead@example.com", reviewer=["sw"])
    grant(db, "lead@example.com", "reviewer", "sw", "standard", lead=True)
    db.commit()
    task = queue(a).json()["tasks"][0]
    _mark_needs_lead(db, task["item_id"])
    assert decide(a, task["id"], "approve").json()["item_trust"] == "pending_review"
    assert decide(b, task["id"], "approve").json()["item_trust"] == "pending_review"
    assert decide(lead, task["id"], "approve").json()["item_trust"] == "verified"


def test_needs_lead_item_one_lead_approval_is_enough(engine: Engine, db: Session) -> None:
    lead = as_user(engine, db, "lead@example.com", reviewer=["sw"])
    grant(db, "lead@example.com", "reviewer", "sw", "standard", lead=True)
    db.commit()
    task = queue(lead).json()["tasks"][0]
    _mark_needs_lead(db, task["item_id"])
    assert decide(lead, task["id"], "approve").json()["item_trust"] == "verified"


def test_two_regular_approvals_still_verify(engine: Engine, db: Session) -> None:
    a = as_user(engine, db, "a@example.com", reviewer=["sw"])
    b = as_user(engine, db, "b@example.com", reviewer=["sw"])
    task = queue(a).json()["tasks"][0]
    assert decide(a, task["id"], "approve").json()["item_trust"] == "pending_review"
    assert decide(b, task["id"], "approve").json()["item_trust"] == "verified"


def test_admin_cli_lead_flag(db: Session) -> None:
    grant(db, "lead@example.com", "reviewer", "ki", "standard", lead=True)
    grant(db, "lead@example.com", "reviewer", "kln-nandi", "nandi")
    db.commit()
    assert "lead@example.com: reviewer [ki/standard (lead), kln-nandi/nandi]" in listing(db)
    revoke(db, "lead@example.com", "reviewer", "ki", None, lead=True)
    db.commit()
    assert "lead@example.com: reviewer [ki/standard, kln-nandi/nandi]" in listing(db)
    user = db.scalar(select(User).where(User.email == "lead@example.com"))
    assert user is not None
    assert db.get(ReviewerLanguage, (user.id, "ki", "standard")) is not None  # still a reviewer
    with pytest.raises(SystemExit, match="--lead"):
        grant(db, "x@example.com", "admin", None, "standard", lead=True)
