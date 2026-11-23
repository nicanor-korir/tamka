"""Reviewer interest (owner decision 2026-11-23): POST /v1/reviewer-interest and the admin CLI."""

import unicodedata
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from tamka.admin.__main__ import interest, interest_contacted, interest_delete
from tamka.models import ReviewerInterest
from tamka.storage import InMemoryObjectStore
from tamka.trust.interest import interest_limiter
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.test_lessons_api import make_client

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
def guest(engine: Engine) -> TestClient:
    c = make_client(engine, InMemoryObjectStore(), pending=False)
    c.post("/v1/session/guest")
    c.headers["X-CSRF-Token"] = c.cookies["tamka_csrf"]
    return c


def rows(db: Session) -> list[ReviewerInterest]:
    db.expire_all()
    return list(db.scalars(select(ReviewerInterest).order_by(ReviewerInterest.id)))


BODY = {"email": "  Wanjiru@Example.com ", "lang": "ki", "consent": True}


def test_stores_email_lang_and_an_nfc_note(guest: TestClient, db: Session) -> None:
    decomposed = "Gĩkũyũ from Nyeri"  # combining tildes (NFD)
    res = guest.post("/v1/reviewer-interest", json={**BODY, "note": f" {decomposed} "})
    assert res.status_code == 204, res.text
    [row] = rows(db)
    assert (row.email, row.lang, row.contacted_at) == ("wanjiru@example.com", "ki", None)
    assert row.note == "Gĩkũyũ from Nyeri"
    assert row.note is not None and unicodedata.is_normalized("NFC", row.note)


def test_sending_again_updates_the_note_and_keeps_one_row(guest: TestClient, db: Session) -> None:
    guest.post("/v1/reviewer-interest", json={**BODY, "note": "Murang'a"})
    guest.post("/v1/reviewer-interest", json={**BODY, "email": "wanjiru@example.com", "note": ""})
    [row] = rows(db)
    assert row.note is None  # an empty note is no note


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({**BODY, "consent": False}, 400, "consent_required"),
        ({**BODY, "email": "not-an-email"}, 400, "validation_error"),
        ({**BODY, "note": "x" * 501}, 400, "validation_error"),
        ({**BODY, "lang": "xx"}, 404, "language_not_found"),
        ({"email": "a@b.co", "lang": "ki"}, 400, "validation_error"),  # consent is required
    ],
)
def test_validation(
    guest: TestClient, db: Session, body: dict[str, object], status: int, code: str
) -> None:
    res = guest.post("/v1/reviewer-interest", json=body)
    assert (res.status_code, res.json()["error"]["code"]) == (status, code)
    assert rows(db) == []


def test_needs_a_session_and_csrf(engine: Engine, guest: TestClient) -> None:
    anon = make_client(engine, InMemoryObjectStore(), pending=False)
    assert anon.post("/v1/reviewer-interest", json=BODY).status_code == 401
    del guest.headers["X-CSRF-Token"]
    assert guest.post("/v1/reviewer-interest", json=BODY).status_code == 403


def test_rate_limited(guest: TestClient) -> None:
    for n in range(5):
        email = f"p{n}@example.com"
        assert guest.post("/v1/reviewer-interest", json={**BODY, "email": email}).status_code == 204
    res = guest.post("/v1/reviewer-interest", json=BODY)
    assert (res.status_code, res.json()["error"]["code"]) == (429, "rate_limited")


def test_admin_cli_lists_marks_contacted_and_deletes(guest: TestClient, db: Session) -> None:
    guest.post("/v1/reviewer-interest", json={**BODY, "note": "Nyeri"})
    guest.post("/v1/reviewer-interest", json={**BODY, "lang": "sw"})
    guest.post("/v1/reviewer-interest", json={**BODY, "email": "other@example.com"})
    listed = interest(db, "ki")
    assert len(listed) == 2 and "wanjiru@example.com (new) · Nyeri" in listed[0]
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
