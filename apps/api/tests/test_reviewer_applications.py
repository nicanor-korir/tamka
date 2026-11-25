"""P7: leads and admins invite or decline reviewer sign-ups (/v1/reviewer/applications)."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tamka.admin.__main__ import grant, revoke
from tamka.auth.email import Email, EmailError
from tamka.auth.session import Learner, encode_session
from tamka.core.db import get_session
from tamka.core.settings import Settings, get_settings
from tamka.main import create_app
from tamka.models import (
    DecisionKind,
    Item,
    Lexeme,
    MagicLink,
    ReviewDecision,
    ReviewerInterest,
    ReviewerLanguage,
    ReviewTask,
    RoleEvent,
    TaskKind,
    User,
    UserRole,
    UserRoleGrant,
)
from tamka.trust import applications, emails
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.test_lessons_api import SECRET

pytestmark = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_applications_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_applications", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


@pytest.fixture(autouse=True)
def _limits() -> None:
    applications.application_limiter.reset()


@pytest.fixture
def outbox(tmp_path: Path) -> Path:
    return tmp_path / "outbox"


class Clients:
    def __init__(self, engine: Engine, db: Session, outbox: Path) -> None:
        self.engine, self.db, self.outbox = engine, db, outbox

    def app(self) -> TestClient:
        app = create_app()

        def session() -> Iterator[Session]:
            with Session(self.engine, expire_on_commit=False) as s:
                yield s

        conf = Settings(session_secret=SECRET, email_outbox_dir=str(self.outbox))
        app.dependency_overrides[get_session] = session
        app.dependency_overrides[get_settings] = lambda: conf
        return TestClient(app)

    def user(self, email: str, *langs: str, lead: bool = False, admin: bool = False) -> TestClient:
        for lang in langs:
            grant(self.db, email, "reviewer", lang, "standard", lead=lead)
        if admin:
            grant(self.db, email, "admin", None, "standard")
        if not langs and not admin:
            self.db.add(User(email=email))
        self.db.commit()
        user = self.db.scalar(select(User).where(User.email == email))
        assert user is not None
        c = self.app()
        c.cookies.set(
            "tamka_session",
            encode_session(Learner("user", user.id), Settings(session_secret=SECRET)),
        )
        c.cookies.set("tamka_csrf", "csrf-token")
        c.headers["X-CSRF-Token"] = "csrf-token"
        return c


@pytest.fixture
def clients(engine: Engine, db: Session, outbox: Path) -> Clients:
    return Clients(engine, db, outbox)


def apply(db: Session, email: str, lang: str, **kw: Any) -> int:
    row = ReviewerInterest(
        email=email, lang=lang, proficiency=kw.pop("proficiency", "native"), **kw
    )
    db.add(row)
    db.commit()
    return row.id


def sent(outbox: Path) -> list[dict[str, Any]]:
    if not outbox.exists():
        return []
    return [json.loads(p.read_text()) for p in sorted(outbox.glob("*.json"))]


def events(db: Session) -> list[RoleEvent]:
    db.expire_all()
    return list(db.scalars(select(RoleEvent).order_by(RoleEvent.id)))


def user_id(db: Session, email: str) -> Any:
    return db.scalar(select(User.id).where(User.email == email))


# ───────────── who may see them ─────────────


def test_learners_and_reviewers_who_lead_nothing_get_403(clients: Clients, db: Session) -> None:
    apply(db, "wanjiru@example.com", "sw")
    learner = clients.user("learner@example.com")
    res = learner.get("/v1/reviewer/applications")
    assert (res.status_code, res.json()["error"]["code"]) == (403, "forbidden_role")
    plain = clients.user("plain@example.com", "sw")
    res = plain.get("/v1/reviewer/applications")
    assert (res.status_code, res.json()["error"]["code"]) == (403, "forbidden_role")
    res = plain.post("/v1/reviewer/applications/1/invite", json={})
    assert res.status_code == 403


def test_a_lead_sees_their_languages_with_masked_emails(clients: Clients, db: Session) -> None:
    sw = apply(db, "wanjiru@example.com", "sw", dialect="Mombasa", note="Hi", can_record=True)
    apply(db, "kiprop@example.com", "kln-nandi")
    lead = clients.user("lead@example.com", "sw", lead=True)
    res = lead.get("/v1/reviewer/applications")
    assert res.status_code == 200, res.text
    page = res.json()
    assert page["languages"] == [{"code": "sw", "name": "Kiswahili", "pending": 1}]
    assert page["can_invite_lead"] is False
    [app] = page["applications"]
    assert app["id"] == sw
    assert (app["email"], app["email_masked"]) == ("wa•••@example.com", True)
    assert (app["proficiency"], app["dialect"], app["note"], app["can_record"]) == (
        "native",
        "Mombasa",
        "Hi",
        True,
    )
    assert app["already_reviewer"] is False
    [me] = page["reviewers"]
    assert me == {
        "lang": "sw",
        "reviewer": "le•••@example.com",
        "you": True,
        "is_lead": True,
        "approvals": 0,
        "overturned": 0,
    }
    res = lead.get("/v1/reviewer/applications?lang=kln-nandi")
    assert (res.status_code, res.json()["error"]["code"]) == (403, "language_not_assigned")


def test_an_admin_sees_every_language_and_whole_emails(clients: Clients, db: Session) -> None:
    apply(db, "wanjiru@example.com", "sw")
    apply(db, "otieno@example.com", "sheng", proficiency="fluent")
    admin = clients.user("owner@example.com", admin=True)
    page = admin.get("/v1/reviewer/applications").json()
    codes = [lang["code"] for lang in page["languages"]]
    assert set(codes) == {"sw", "ki", "kln-nandi", "sheng", "en-KE"}
    assert page["can_invite_lead"] is True
    assert {a["email"] for a in page["applications"]} == {
        "wanjiru@example.com",
        "otieno@example.com",
    }
    only = admin.get("/v1/reviewer/applications?lang=sheng").json()["applications"]
    assert [(a["lang"], a["proficiency"], a["email_masked"]) for a in only] == [
        ("sheng", "fluent", False)
    ]


# ───────────── invite ─────────────


def test_invite_grants_emails_a_welcome_link_and_deletes_the_sign_up(
    clients: Clients, db: Session, outbox: Path
) -> None:
    app_id = apply(db, "wanjiru@example.com", "sw")
    lead = clients.user("lead@example.com", "sw", lead=True)
    res = lead.post(f"/v1/reviewer/applications/{app_id}/invite", json={})
    assert res.status_code == 200, res.text
    assert res.json() == {"id": app_id, "lang": "sw", "role": "reviewer", "emailed": True}

    db.expire_all()
    assert db.get(ReviewerInterest, app_id) is None
    new = user_id(db, "wanjiru@example.com")
    assert db.get(UserRoleGrant, (new, UserRole.reviewer)) is not None
    row = db.get(ReviewerLanguage, (new, "sw", "standard"))
    assert row is not None and row.is_lead is False
    [event] = [e for e in events(db) if e.event == "invited"]
    assert (event.role, event.lang, event.user_id, event.emailed) == ("reviewer", "sw", new, True)
    assert event.actor_id == user_id(db, "lead@example.com")

    [mail] = [m for m in sent(outbox) if m["to"] == "wanjiru@example.com"]
    assert mail["subject"] == "You're invited to review Kiswahili on Tamka"
    link = urlsplit(mail["link"])
    assert link.path == "/auth/callback"
    query = parse_qs(link.query)
    assert query["next"] == ["/reviewer?welcome=1"]
    assert mail["link"] in mail["text"] and "72 hours" in mail["text"]
    [stored] = db.scalars(select(MagicLink).where(MagicLink.email == "wanjiru@example.com"))
    assert stored.expires_at > datetime.now(UTC) + timedelta(hours=71)

    # The invited person signs in with the link and the reviewer desk opens for them.
    browser = clients.app()
    verified = browser.post("/v1/auth/verify", json={"token": query["token"][0]})
    assert verified.status_code == 200, verified.text
    assert verified.json()["user"]["email"] == "wanjiru@example.com"
    assert browser.get("/v1/reviewer/queue?lang=sw").status_code == 200


def test_invite_keeps_the_applicants_area_on_the_grant(clients: Clients, db: Session) -> None:
    """A4 (C-01): the dialect or area they gave is stored on their reviewer grant, shown to
    admins on /admin/people and to the reviewer on their own desk (GET /v1/me)."""
    app_id = apply(db, "chebet@example.com", "kln-nandi", dialect="Kapsabet, Nandi Hills")
    admin = clients.user("owner@example.com", admin=True)
    assert admin.post(f"/v1/reviewer/applications/{app_id}/invite", json={}).status_code == 200
    db.expire_all()
    new = user_id(db, "chebet@example.com")
    row = db.get(ReviewerLanguage, (new, "kln-nandi", "standard"))
    assert row is not None and row.area == "Kapsabet, Nandi Hills"
    assert row.dialect == "standard"  # the review key is unchanged
    people = admin.get("/v1/admin/people", params={"q": "chebet@"}).json()["people"]
    assert people[0]["languages"] == [
        {
            "lang": "kln-nandi",
            "dialect": "standard",
            "is_lead": False,
            "area": "Kapsabet, Nandi Hills",
        }
    ]
    desk = clients.app()
    desk.cookies.set(
        "tamka_session", encode_session(Learner("user", new), Settings(session_secret=SECRET))
    )
    me = desk.get("/v1/me").json()
    assert me["reviewer_languages"] == [
        {"lang": "kln-nandi", "is_lead": False, "area": "Kapsabet, Nandi Hills"}
    ]
    # A sign-up without an area keeps what the grant has; a new area replaces it.
    again = apply(db, "chebet@example.com", "kln-nandi")
    admin.post(f"/v1/reviewer/applications/{again}/invite", json={})
    db.expire_all()
    assert db.get(ReviewerLanguage, (new, "kln-nandi", "standard")).area == "Kapsabet, Nandi Hills"  # type: ignore[union-attr]
    third = apply(db, "chebet@example.com", "kln-nandi", dialect="Mosop")
    admin.post(f"/v1/reviewer/applications/{third}/invite", json={})
    db.expire_all()
    assert db.get(ReviewerLanguage, (new, "kln-nandi", "standard")).area == "Mosop"  # type: ignore[union-attr]
    # The database refuses an area longer than the sign-up form allows.
    with pytest.raises(DBAPIError, match="reviewer_languages_area_check"):
        db.execute(
            text("UPDATE reviewer_languages SET area = repeat('x', 81) WHERE user_id = :u"),
            {"u": new},
        )
        db.commit()
    db.rollback()


def test_invite_finds_an_existing_account(clients: Clients, db: Session) -> None:
    clients.user("wanjiru@example.com")  # already a learner
    app_id = apply(db, "Wanjiru@Example.com", "sw")
    admin = clients.user("owner@example.com", admin=True)
    assert admin.post(f"/v1/reviewer/applications/{app_id}/invite", json={}).status_code == 200
    db.expire_all()
    assert len(db.scalars(select(User).where(User.email == "wanjiru@example.com")).all()) == 1


def test_only_an_admin_invites_a_lead(clients: Clients, db: Session) -> None:
    app_id = apply(db, "kiprop@example.com", "kln-nandi")
    lead = clients.user("lead@example.com", "kln-nandi", lead=True)
    res = lead.post(f"/v1/reviewer/applications/{app_id}/invite", json={"role": "lead"})
    assert (res.status_code, res.json()["error"]["code"]) == (403, "forbidden_role")
    admin = clients.user("owner@example.com", admin=True)
    res = admin.post(f"/v1/reviewer/applications/{app_id}/invite", json={"role": "lead"})
    assert res.status_code == 200 and res.json()["role"] == "lead"
    db.expire_all()
    row = db.get(ReviewerLanguage, (user_id(db, "kiprop@example.com"), "kln-nandi", "standard"))
    assert row is not None and row.is_lead is True
    assert [(e.event, e.role) for e in events(db) if e.event == "invited"] == [("invited", "lead")]


def test_an_email_failure_keeps_the_grant_and_the_sign_up(
    clients: Clients, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken:
        def send(self, email: Email) -> None:
            raise EmailError("Resend returned 500")

    app_id = apply(db, "wanjiru@example.com", "sw")
    lead = clients.user("lead@example.com", "sw", lead=True)
    with monkeypatch.context() as m:
        m.setattr(emails, "get_email_sender", lambda settings: Broken())
        res = lead.post(f"/v1/reviewer/applications/{app_id}/invite", json={})
    assert res.status_code == 200 and res.json()["emailed"] is False
    db.expire_all()
    assert db.get(ReviewerInterest, app_id) is not None  # still listed, to send again
    assert db.get(ReviewerLanguage, (user_id(db, "wanjiru@example.com"), "sw", "standard"))
    res = lead.post(f"/v1/reviewer/applications/{app_id}/invite", json={})
    assert res.json()["emailed"] is True
    db.expire_all()
    assert db.get(ReviewerInterest, app_id) is None
    assert [e.emailed for e in events(db) if e.event == "invited"] == [False, True]


def test_a_lead_cant_handle_another_languages_sign_up(clients: Clients, db: Session) -> None:
    app_id = apply(db, "kiprop@example.com", "kln-nandi")
    lead = clients.user("lead@example.com", "sw", lead=True)
    for action in ("invite", "decline"):
        res = lead.post(f"/v1/reviewer/applications/{app_id}/{action}", json={})
        assert (res.status_code, res.json()["error"]["code"]) == (403, "language_not_assigned")
    res = lead.post("/v1/reviewer/applications/999999/invite", json={})
    assert (res.status_code, res.json()["error"]["code"]) == (404, "application_not_found")
    del lead.headers["X-CSRF-Token"]
    res = lead.post(f"/v1/reviewer/applications/{app_id}/decline", json={})
    assert (res.status_code, res.json()["error"]["code"]) == (403, "csrf_failed")
    db.expire_all()
    assert db.get(ReviewerInterest, app_id) is not None


# ───────────── decline ─────────────


def test_decline_sends_a_polite_email_and_deletes(
    clients: Clients, db: Session, outbox: Path
) -> None:
    polite = apply(db, "wanjiru@example.com", "sw")
    quiet = apply(db, "otieno@example.com", "sw")
    lead = clients.user("lead@example.com", "sw", lead=True)
    res = lead.post(f"/v1/reviewer/applications/{polite}/decline", json={})
    assert res.json() == {"id": polite, "lang": "sw", "emailed": True}
    res = lead.post(f"/v1/reviewer/applications/{quiet}/decline", json={"send_email": False})
    assert res.json()["emailed"] is False
    db.expire_all()
    assert db.get(ReviewerInterest, polite) is None and db.get(ReviewerInterest, quiet) is None
    assert user_id(db, "wanjiru@example.com") is None  # no account for a declined applicant
    declined = [e for e in events(db) if e.event == "declined"]
    assert [(e.lang, e.user_id, e.emailed) for e in declined] == [
        ("sw", None, True),
        ("sw", None, False),
    ]
    mails = [m for m in sent(outbox) if m["to"] in ("wanjiru@example.com", "otieno@example.com")]
    assert [m["to"] for m in mails] == ["wanjiru@example.com"]
    assert mails[0]["subject"] == "About reviewing Kiswahili on Tamka"
    assert mails[0]["link"] is None and "http" not in mails[0]["text"]
    res = lead.post(f"/v1/reviewer/applications/{polite}/decline", json={})
    assert res.status_code == 404


# ───────────── audit ─────────────


def test_role_events_are_append_only_and_hold_no_email(clients: Clients, db: Session) -> None:
    grant(db, "someone@example.com", "reviewer", "sw", "standard")
    revoke(db, "someone@example.com", "reviewer", "sw", None)
    db.commit()
    rows = [(e.event, e.role, e.lang, e.actor_id) for e in events(db)]
    assert rows == [
        ("granted", "reviewer", "sw", None),
        ("revoked", "reviewer", "sw", None),
        ("revoked", "reviewer", None, None),  # A7 (C-01): their last language took the role
    ]
    columns = set(RoleEvent.__table__.columns.keys())
    assert [c for c in columns if "email" in c] == ["emailed"]  # a flag, never an address
    with pytest.raises(DBAPIError, match="append-only"), clients.engine.begin() as conn:
        conn.execute(text("UPDATE role_events SET emailed = true"))
    with pytest.raises(DBAPIError, match="append-only"), clients.engine.begin() as conn:
        conn.execute(text("DELETE FROM role_events"))


# ───────────── agreement ─────────────


def test_agreement_counts_approvals_others_later_rejected_or_corrected(
    clients: Clients, db: Session
) -> None:
    admin = clients.user("owner@example.com", admin=True)
    clients.user("a@example.com", "sw")
    clients.user("bee@example.com", "sw")
    a, b = user_id(db, "a@example.com"), user_id(db, "bee@example.com")
    items = db.scalars(
        select(Item.id).where(Item.lesson_id.like("sw.%")).order_by(Item.id).limit(3)
    ).all()
    word = db.scalar(select(Lexeme.id).where(Lexeme.lang == "sw").order_by(Lexeme.id).limit(1))
    assert len(items) == 3 and word is not None
    t0 = datetime(2026, 11, 1, tzinfo=UTC)

    def task(item: str | None = None, lexeme: str | None = None) -> Any:
        kind = TaskKind.new_content if item else TaskKind.lexeme
        row = ReviewTask(kind=kind, item_id=item, lexeme_id=lexeme, lang="sw", status="resolved")
        db.add(row)
        db.flush()
        return row.id

    def decide(task_id: Any, who: Any, kind: DecisionKind, rev: int, minutes: int) -> None:
        db.add(
            ReviewDecision(
                task_id=task_id,
                reviewer_id=who,
                decision=kind,
                item_revision=rev,
                created_at=t0 + timedelta(minutes=minutes),
            )
        )

    rejected, agreed, earlier = task(items[0]), task(items[1]), task(items[2])
    corrected = task(lexeme=word)
    decide(rejected, a, DecisionKind.approve, 1, 0)
    decide(rejected, b, DecisionKind.reject, 1, 5)  # overturned
    decide(agreed, a, DecisionKind.approve, 1, 0)
    decide(agreed, b, DecisionKind.approve, 1, 5)  # agreed
    decide(corrected, a, DecisionKind.approve, 1, 0)
    decide(corrected, b, DecisionKind.edit, 1, 5)  # overturned (a correction)
    decide(earlier, b, DecisionKind.reject, 1, 0)
    decide(earlier, a, DecisionKind.approve, 2, 5)  # a later revision: not overturned
    db.commit()

    rows = admin.get("/v1/reviewer/applications?lang=sw").json()["reviewers"]
    got = {r["reviewer"]: (r["approvals"], r["overturned"], r["you"]) for r in rows}
    assert got == {"a@example.com": (4, 2, False), "bee@example.com": (1, 0, False)}
