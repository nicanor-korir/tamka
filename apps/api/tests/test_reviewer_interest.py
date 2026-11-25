"""Reviewer interest (owner decision 2026-11-23; P7): POST /v1/reviewer-interest and the CLI."""

import json
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from tamka.admin.__main__ import grant, interest, interest_contacted, interest_delete
from tamka.auth.email import Email, EmailError
from tamka.core.db import get_session
from tamka.core.settings import Settings, get_settings
from tamka.main import create_app
from tamka.models import ReviewerInterest, User
from tamka.trust import emails
from tamka.trust.interest import interest_limiter
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.test_lessons_api import SECRET

pytestmark = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_interest_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_interest", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture(autouse=True)
def _limits() -> None:
    interest_limiter.reset()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


@pytest.fixture
def outbox(tmp_path: Path) -> Path:
    return tmp_path / "outbox"


def make_client(engine: Engine, **settings: Any) -> TestClient:
    """A client whose API uses `settings` (console email, optional outbox dir)."""
    app = create_app()

    def session() -> Iterator[Session]:
        with Session(engine, expire_on_commit=False) as s:
            yield s

    conf = Settings(session_secret=SECRET, **settings)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_settings] = lambda: conf
    return TestClient(app)


def make_guest(engine: Engine, **settings: Any) -> TestClient:
    c = make_client(engine, **settings)
    c.post("/v1/session/guest")
    c.headers["X-CSRF-Token"] = c.cookies["tamka_csrf"]
    return c


@pytest.fixture
def guest(engine: Engine, outbox: Path) -> TestClient:
    return make_guest(
        engine,
        email_outbox_dir=str(outbox),
        reviewer_signup_notify="owner@example.com, lead@example.com",
    )


def rows(db: Session) -> list[ReviewerInterest]:
    db.expire_all()
    return list(db.scalars(select(ReviewerInterest).order_by(ReviewerInterest.id)))


def sent(outbox: Path) -> list[dict[str, Any]]:
    if not outbox.exists():
        return []
    return [json.loads(p.read_text()) for p in sorted(outbox.glob("*.json"))]


BODY: dict[str, Any] = {
    "email": "  Wanjiru@Example.com ",
    "lang": "ki",
    "proficiency": "native",
    "consent": True,
}


def test_stores_email_lang_and_an_nfc_note(guest: TestClient, db: Session) -> None:
    decomposed = "Gĩkũyũ from Nyeri"  # combining tildes (NFD)
    res = guest.post("/v1/reviewer-interest", json={**BODY, "note": f" {decomposed} "})
    assert res.status_code == 204, res.text
    [row] = rows(db)
    assert (row.email, row.lang, row.contacted_at) == ("wanjiru@example.com", "ki", None)
    assert row.note == "Gĩkũyũ from Nyeri"
    assert row.note is not None and unicodedata.is_normalized("NFC", row.note)
    assert (row.proficiency, row.dialect, row.can_record) == ("native", None, False)


def test_stores_proficiency_dialect_and_can_record(guest: TestClient, db: Session) -> None:
    body = {**BODY, "lang": "sheng", "proficiency": "fluent", "dialect": "  Eastlands,\n Nairobi "}
    res = guest.post("/v1/reviewer-interest", json={**body, "can_record": True})
    assert res.status_code == 204, res.text
    [row] = rows(db)
    assert (row.lang, row.proficiency, row.dialect, row.can_record) == (
        "sheng",
        "fluent",
        "Eastlands, Nairobi",
        True,
    )


def test_sending_again_updates_the_row_and_keeps_one(guest: TestClient, db: Session) -> None:
    guest.post("/v1/reviewer-interest", json={**BODY, "note": "Murang'a", "dialect": "Murang'a"})
    again = {**BODY, "email": "wanjiru@example.com", "note": "", "proficiency": "fluent"}
    guest.post("/v1/reviewer-interest", json=again)
    [row] = rows(db)
    assert row.note is None  # an empty note is no note
    assert (row.proficiency, row.dialect) == ("fluent", None)


def test_a_new_sign_up_thanks_the_applicant_and_notifies_the_owner(
    guest: TestClient, outbox: Path
) -> None:
    body = {**BODY, "lang": "kln-nandi", "dialect": "Kapsabet", "note": "<b>hi</b>"}
    assert guest.post("/v1/reviewer-interest", json=body).status_code == 204
    mail = sent(outbox)
    assert sorted(m["to"] for m in mail) == [
        "lead@example.com",
        "owner@example.com",
        "wanjiru@example.com",
    ]
    thanks = next(m for m in mail if m["to"] == "wanjiru@example.com")
    assert thanks["subject"] == "Thanks for offering to review Nandi"
    assert thanks["link"] is None and "http" not in thanks["text"] and "<a" not in thanks["html"]
    notice = next(m for m in mail if m["to"] == "owner@example.com")
    assert notice["subject"] == "New reviewer sign-up for Nandi"
    assert "wanjiru" not in notice["subject"]
    assert "Email: wanjiru@example.com" in notice["text"]
    assert "Dialect or area: Kapsabet" in notice["text"]
    assert notice["link"] == "http://localhost:3000/reviewer/applications?lang=kln-nandi"
    assert "&lt;b&gt;hi&lt;/b&gt;" in notice["html"] and "<b>hi" not in notice["html"]

    # Sending the form again updates the row; nobody is emailed twice.
    assert guest.post("/v1/reviewer-interest", json={**body, "note": "x"}).status_code == 204
    assert len(sent(outbox)) == 3


def test_a_sign_up_also_notifies_that_languages_leads(
    engine: Engine, db: Session, outbox: Path
) -> None:
    """A3 (C-01): the language's leads get the notice too, once each (an address also in
    REVIEWER_SIGNUP_NOTIFY isn't emailed twice), with the applicant's email masked unless they're
    an admin. Leads of other languages, plain reviewers and closed accounts get nothing."""
    grant(db, "nandi-lead@example.com", "reviewer", "kln-nandi", "standard", lead=True)
    grant(db, "Owner@Example.com", "reviewer", "kln-nandi", "standard", lead=True)
    grant(db, "admin-lead@example.com", "reviewer", "kln-nandi", "standard", lead=True)
    grant(db, "admin-lead@example.com", "admin", None, "standard")
    grant(db, "nandi-reviewer@example.com", "reviewer", "kln-nandi", "standard")
    grant(db, "sw-lead@example.com", "reviewer", "sw", "standard", lead=True)
    grant(db, "closing@example.com", "reviewer", "kln-nandi", "standard", lead=True)
    closing = db.scalar(select(User).where(User.email == "closing@example.com"))
    assert closing is not None
    closing.deletion_requested_at = closing.created_at
    closing.deletion_due_at = closing.created_at
    db.commit()
    guest = make_guest(
        engine, email_outbox_dir=str(outbox), reviewer_signup_notify="owner@example.com"
    )
    body = {**BODY, "lang": "kln-nandi"}
    assert guest.post("/v1/reviewer-interest", json=body).status_code == 204
    mail = sent(outbox)
    assert sorted(m["to"] for m in mail) == [
        "admin-lead@example.com",
        "nandi-lead@example.com",
        "owner@example.com",
        "wanjiru@example.com",
    ]
    notices = {m["to"]: m for m in mail if m["subject"] == "New reviewer sign-up for Nandi"}
    assert "Email: wa•••@example.com" in notices["nandi-lead@example.com"]["text"]
    assert "wanjiru@example.com" not in notices["nandi-lead@example.com"]["text"]
    assert "Email: wanjiru@example.com" in notices["admin-lead@example.com"]["text"]
    assert "Email: wanjiru@example.com" in notices["owner@example.com"]["text"]
    assert all("wanjiru" not in m["subject"] for m in mail)

    # The flag turns it off: only REVIEWER_SIGNUP_NOTIFY.
    outbox_off = outbox.parent / "off"
    off = make_guest(
        engine,
        email_outbox_dir=str(outbox_off),
        reviewer_signup_notify="owner@example.com",
        reviewer_signup_notify_leads=False,
    )
    interest_limiter.reset()
    assert (
        off.post("/v1/reviewer-interest", json={**body, "email": "kip@example.com"}).status_code
        == 204
    )
    assert sorted(m["to"] for m in sent(outbox_off)) == ["kip@example.com", "owner@example.com"]


def test_no_notice_without_reviewer_signup_notify(engine: Engine, outbox: Path) -> None:
    quiet = make_guest(engine, email_outbox_dir=str(outbox))
    assert quiet.post("/v1/reviewer-interest", json=BODY).status_code == 204
    assert [m["to"] for m in sent(outbox)] == ["wanjiru@example.com"]


def test_an_email_failure_never_loses_the_sign_up(
    guest: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken:
        def send(self, email: Email) -> None:
            raise EmailError("Resend returned 500")

    monkeypatch.setattr(emails, "get_email_sender", lambda settings: Broken())
    assert guest.post("/v1/reviewer-interest", json=BODY).status_code == 204
    assert [r.email for r in rows(db)] == ["wanjiru@example.com"]


def test_honeypot_looks_accepted_and_stores_nothing(
    guest: TestClient, db: Session, outbox: Path
) -> None:
    res = guest.post("/v1/reviewer-interest", json={**BODY, "website": "http://spam.example"})
    assert res.status_code == 204
    assert rows(db) == [] and sent(outbox) == []


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({**BODY, "consent": False}, 400, "consent_required"),
        ({**BODY, "email": "not-an-email"}, 400, "validation_error"),
        ({**BODY, "note": "x" * 501}, 400, "validation_error"),
        ({**BODY, "dialect": "x" * 81}, 400, "validation_error"),
        ({**BODY, "proficiency": "learning"}, 400, "validation_error"),
        ({k: v for k, v in BODY.items() if k != "proficiency"}, 400, "validation_error"),
        ({**BODY, "lang": "xx"}, 404, "language_not_found"),
        ({"email": "a@b.co", "lang": "ki", "proficiency": "native"}, 400, "validation_error"),
    ],
)
def test_validation(
    guest: TestClient, db: Session, body: dict[str, object], status: int, code: str
) -> None:
    res = guest.post("/v1/reviewer-interest", json=body)
    assert (res.status_code, res.json()["error"]["code"]) == (status, code)
    assert rows(db) == []


def test_sheng_is_open_for_sign_up_although_it_is_coming_soon(
    guest: TestClient, db: Session
) -> None:
    assert guest.post("/v1/reviewer-interest", json={**BODY, "lang": "sheng"}).status_code == 204
    assert [r.lang for r in rows(db)] == ["sheng"]


def test_needs_a_session_and_csrf(engine: Engine, guest: TestClient) -> None:
    anon = make_client(engine)
    assert anon.post("/v1/reviewer-interest", json=BODY).status_code == 401
    del guest.headers["X-CSRF-Token"]
    assert guest.post("/v1/reviewer-interest", json=BODY).status_code == 403


def test_rate_limited_per_learner_and_ip(guest: TestClient) -> None:
    for n in range(5):
        email = f"p{n}@example.com"
        assert guest.post("/v1/reviewer-interest", json={**BODY, "email": email}).status_code == 204
    res = guest.post("/v1/reviewer-interest", json=BODY)
    assert (res.status_code, res.json()["error"]["code"]) == (429, "rate_limited")


def test_rate_limited_per_email(engine: Engine) -> None:
    def from_ip(n: int) -> TestClient:  # a new guest behind a proxy, with its own address
        c = make_guest(engine, trusted_proxy_hops=1)
        c.headers["X-Forwarded-For"] = f"10.0.0.{n}"
        return c

    for n in range(5):
        assert from_ip(n).post("/v1/reviewer-interest", json=BODY).status_code == 204
    other = from_ip(99)
    res = other.post("/v1/reviewer-interest", json=BODY)
    assert (res.status_code, res.json()["error"]["code"]) == (429, "rate_limited")
    # The same guest and address with another email is fine.
    body = {**BODY, "email": "someone@example.com"}
    assert other.post("/v1/reviewer-interest", json=body).status_code == 204


def test_admin_cli_lists_marks_contacted_and_deletes(guest: TestClient, db: Session) -> None:
    guest.post("/v1/reviewer-interest", json={**BODY, "note": "Nyeri", "dialect": "Nyeri"})
    guest.post("/v1/reviewer-interest", json={**BODY, "lang": "sw", "can_record": True})
    guest.post("/v1/reviewer-interest", json={**BODY, "email": "other@example.com"})
    listed = interest(db, "ki")
    assert len(listed) == 2 and "wanjiru@example.com (new) [native, Nyeri] · Nyeri" in listed[0]
    assert "[native, can record]" in interest(db, "sw")[0]
    first = rows(db)[0]
    assert "contacted" in interest_contacted(db, first.id)
    db.commit()
    assert "(contacted " in interest(db, "ki")[0]
    assert interest_delete(db, " Wanjiru@example.com") == (
        "deleted 2 reviewer interest row(s) for wanjiru@example.com"
    )
    db.commit()
    assert [r.email for r in rows(db)] == ["other@example.com"]
    with pytest.raises(SystemExit):
        interest_contacted(db, 999_999)
