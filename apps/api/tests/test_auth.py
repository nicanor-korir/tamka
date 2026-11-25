"""M3-06: magic links, verification, guest → user merge, logout, email providers."""

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from starlette.requests import Request

from alembic import command
from tamka.auth.email import (
    RESEND_URL,
    ConsoleSender,
    EmailError,
    ResendSender,
    get_email_sender,
    magic_link_email,
)
from tamka.auth.magic import magic_link_limiter
from tamka.content.load import load_content
from tamka.core.db import get_session
from tamka.core.ratelimit import client_ip
from tamka.core.settings import Settings, get_settings
from tamka.main import create_app
from tamka.models import Attempt, Guest, Item, MagicLink, User
from tamka.storage import InMemoryObjectStore, get_object_store
from tests.dbutil import FIXTURE_CONTENT, alembic_config, scratch_database
from tests.test_lessons_api import SECRET, attempt, play, right_answer

pytestmark = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with scratch_database("tamka_test_auth") as url:
        command.upgrade(alembic_config(url), "head")
        eng = create_engine(url)
        with Session(eng) as db:
            load_content(db, FIXTURE_CONTENT)
            db.commit()
        yield eng
        eng.dispose()


@pytest.fixture(autouse=True)
def _fresh_limits() -> None:
    magic_link_limiter.reset()


@pytest.fixture
def outbox(tmp_path: Path) -> Path:
    return tmp_path / "outbox"


@pytest.fixture
def new_client(engine: Engine, outbox: Path) -> Any:
    settings = Settings(
        session_secret=SECRET,
        fsrs_fuzzing=False,
        email_provider="console",
        email_outbox_dir=str(outbox),
        web_base_url="http://web.test",
    )

    def factory() -> TestClient:
        app = create_app()

        def session() -> Iterator[Session]:
            with Session(engine, expire_on_commit=False) as db:
                yield db

        app.dependency_overrides[get_session] = session
        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_object_store] = lambda: InMemoryObjectStore()
        return TestClient(app)

    return factory


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def as_guest(client: TestClient) -> TestClient:
    client.post("/v1/session/guest")
    client.headers["X-CSRF-Token"] = client.cookies["tamka_csrf"]
    return client


def latest_link(outbox: Path) -> str:
    files = sorted(outbox.glob("*.json"))
    assert files, "no email in the outbox"
    link: str = json.loads(files[-1].read_text())["link"]
    return link


def token_of(link: str) -> str:
    return link.split("token=", 1)[1]


def request_link(client: TestClient, email: str) -> Any:
    return client.post("/v1/auth/magic-link", json={"email": email})


# ───────────── magic link ─────────────


def test_magic_link_sends_email_and_stores_only_a_hash(
    new_client: Any, outbox: Path, db: Session
) -> None:
    guest = as_guest(new_client())
    res = request_link(guest, "  Wanjiru@Example.COM ")
    assert res.status_code == 204
    link = latest_link(outbox)
    assert link.startswith("http://web.test/auth/callback?token=")
    email = json.loads(sorted(outbox.glob("*.json"))[-1].read_text())
    assert email["to"] == "wanjiru@example.com"
    stored = db.scalar(select(MagicLink).where(MagicLink.email == "wanjiru@example.com"))
    assert stored is not None
    assert stored.token_hash != token_of(link) and len(stored.token_hash) == 64
    assert stored.guest_id is not None
    assert stored.expires_at - datetime.now(UTC) <= timedelta(minutes=15)


def test_magic_link_needs_session_csrf_and_a_real_address(new_client: Any) -> None:
    anon = new_client()
    assert request_link(anon, "a@example.com").status_code == 401
    anon.post("/v1/session/guest")
    assert request_link(anon, "a@example.com").status_code == 403
    guest = as_guest(new_client())
    bad = request_link(guest, "not-an-email")
    assert (bad.status_code, bad.json()["error"]["code"]) == (400, "validation_error")


def test_magic_link_rate_limit(new_client: Any) -> None:
    guest = as_guest(new_client())
    for _ in range(5):
        assert request_link(guest, "limit@example.com").status_code == 204
    res = request_link(guest, "limit@example.com")
    assert (res.status_code, res.json()["error"]["code"]) == (429, "rate_limited")
    # Same IP, different address: the per-IP limit also applies.
    assert request_link(guest, "other@example.com").status_code == 429


# ───────────── verify and merge ─────────────


def test_guest_progress_follows_to_a_second_browser(
    new_client: Any, outbox: Path, db: Session
) -> None:
    """M3-06 AC: guest does a lesson → signs up → the same progress is on a second browser."""
    first = as_guest(new_client())
    first.post(
        "/v1/enrolments", json={"lang": "sw", "goal": "travel", "daily_min": 5, "level": "new"}
    )
    run = play(first, db, "sw.u01.l01")
    first.post(
        "/v1/lessons/sw.u01.l01/complete",
        json={"duration_ms": 300_000, "lesson_session_id": run.token},
    )
    guest_id = first.get("/v1/me").json()["id"]
    attempts_before = db.execute(
        text(
            "SELECT id, item_id, verdict, answer, created_at FROM attempts "
            "WHERE guest_id = :g ORDER BY id"
        ),
        {"g": guest_id},
    ).all()
    assert attempts_before

    request_link(first, "learner@example.com")
    second = new_client()  # another browser: no cookies at all
    res = second.post("/v1/auth/verify", json={"token": token_of(latest_link(outbox))})
    assert res.status_code == 200, res.text
    user = res.json()["user"]
    assert user["email"] == "learner@example.com"

    me = second.get("/v1/me").json()
    assert (me["kind"], me["email"], [e["lang"] for e in me["enrolments"]]) == (
        "user", "learner@example.com", ["sw"],
    )  # fmt: skip
    lessons = second.get("/v1/courses/sw/path").json()["units"][0]["lessons"]
    assert lessons[0]["state"] == "done"

    db.expire_all()
    after = db.execute(
        text(
            "SELECT id, item_id, verdict, answer, created_at FROM attempts "
            "WHERE user_id = :u ORDER BY id"
        ),
        {"u": user["id"]},
    ).all()
    assert after == attempts_before  # re-owned, otherwise untouched
    assert (
        db.scalar(select(func.count()).select_from(Attempt).where(Attempt.guest_id == guest_id))
        == 0
    )
    guest = db.get(Guest, guest_id)
    assert guest is not None and str(guest.merged_into) == user["id"]
    # S-01: the first browser's guest cookie is not a sign-in (its progress is the account's
    # now); that browser signs in with a link of its own. See the takeover test below.
    assert first.get("/v1/me").status_code == 401


def test_requesting_a_link_for_someone_else_never_signs_the_requester_in(
    new_client: Any, outbox: Path, db: Session
) -> None:
    """S-01 (High): a guest asks for a link to someone else's address; the owner of the address
    opens it. The requester's cookie must not become that account's session (account takeover
    with one click), and asking again for a new guest session gives a fresh, empty guest."""
    owner = as_guest(new_client())
    request_link(owner, "owner@example.com")
    owner.post("/v1/auth/verify", json={"token": token_of(latest_link(outbox))})
    owner_id = owner.get("/v1/me").json()["id"]

    attacker = as_guest(new_client())
    attacker_guest = attacker.get("/v1/me").json()["id"]
    request_link(attacker, "owner@example.com")  # the link goes to the owner's inbox
    victim_browser = new_client()
    res = victim_browser.post("/v1/auth/verify", json={"token": token_of(latest_link(outbox))})
    assert res.status_code == 200 and res.json()["user"]["id"] == owner_id
    assert victim_browser.get("/v1/me").json()["id"] == owner_id  # the clicking browser: yes

    me = attacker.get("/v1/me")
    assert (me.status_code, me.json()["error"]["code"]) == (401, "auth_required")
    for path in ("/v1/me/settings", "/v1/me/export", "/v1/me/progress?lang=sw"):
        assert attacker.get(path).status_code == 401, path
    db.expire_all()
    merged = db.get(Guest, uuid.UUID(attacker_guest))
    assert merged is not None and str(merged.merged_into) == owner_id
    # A new guest session is a different, empty guest.
    fresh = attacker.post("/v1/session/guest")
    assert fresh.status_code == 200 and fresh.json()["guest_id"] != attacker_guest
    attacker.headers["X-CSRF-Token"] = attacker.cookies["tamka_csrf"]
    assert attacker.get("/v1/me").json()["kind"] == "guest"


def test_link_works_once_and_expires(new_client: Any, outbox: Path, db: Session) -> None:
    guest = as_guest(new_client())
    request_link(guest, "once@example.com")
    token = token_of(latest_link(outbox))
    assert new_client().post("/v1/auth/verify", json={"token": token}).status_code == 200
    again = new_client().post("/v1/auth/verify", json={"token": token})
    assert (again.status_code, again.json()["error"]["code"]) == (400, "invalid_token")

    request_link(guest, "late@example.com")
    late = token_of(latest_link(outbox))
    db.execute(
        text(
            "UPDATE magic_links SET expires_at = now() - interval '1 minute' "
            "WHERE email = 'late@example.com'"
        )
    )
    db.commit()
    res = new_client().post("/v1/auth/verify", json={"token": late})
    assert res.json()["error"]["code"] == "invalid_token"
    unknown = new_client().post("/v1/auth/verify", json={"token": "x" * 43})
    assert unknown.json()["error"]["code"] == "invalid_token"


def test_signing_in_again_merges_the_new_browsers_guest(
    new_client: Any, outbox: Path, db: Session
) -> None:
    a = as_guest(new_client())
    request_link(a, "twice@example.com")
    new_client().post("/v1/auth/verify", json={"token": token_of(latest_link(outbox))})
    # Later, a guest in another browser plays a lesson, then signs in with the same email.
    b = as_guest(new_client())
    play(b, db, "ki.u01.l01")
    b_guest = b.get("/v1/me").json()["id"]
    request_link(b, "twice@example.com")
    res = b.post("/v1/auth/verify", json={"token": token_of(latest_link(outbox))})
    assert res.status_code == 200
    user = db.scalar(select(User).where(User.email == "twice@example.com"))
    assert user is not None
    db.expire_all()
    g = db.get(Guest, b_guest)
    assert g is not None and g.merged_into == user.id
    owned = db.scalar(select(func.count()).select_from(Attempt).where(Attempt.user_id == user.id))
    assert (owned or 0) > 0


def test_a_merged_guests_attempt_keys_still_replay(
    new_client: Any, outbox: Path, db: Session
) -> None:
    """An answer queued offline as a guest and retried after signing in on the same device is a
    replay: the merge moves the keyed attempt to the user unchanged (idempotency key, 2026-11-23).
    """
    client = as_guest(new_client())
    dto = client.get("/v1/lessons/sw.u01.l01").json()["items"][0]
    item = db.get(Item, dto["id"])
    assert item is not None
    key = str(uuid.uuid4())
    first = attempt(client, dto, right_answer(dto, item), idempotency_key=key)
    assert first.status_code == 200, first.text
    request_link(client, "replay@example.com")
    res = client.post("/v1/auth/verify", json={"token": token_of(latest_link(outbox))})
    assert res.status_code == 200, res.text
    client.headers["X-CSRF-Token"] = client.cookies["tamka_csrf"]
    again = attempt(client, dto, right_answer(dto, item), idempotency_key=key)
    assert again.status_code == 200, again.text
    assert again.json() == first.json()
    db.expire_all()
    rows = db.scalars(select(Attempt).where(Attempt.idempotency_key == uuid.UUID(key))).all()
    assert len(rows) == 1 and rows[0].user_id is not None and rows[0].guest_id is None


def test_merge_conflicts_keep_later_card_and_users_enrolment(
    new_client: Any, outbox: Path, db: Session
) -> None:
    user = User(email="conflict@example.com")
    guest = Guest()
    db.add_all([user, guest])
    db.flush()
    early, late = datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 11, 20, tzinfo=UTC)
    db.execute(
        text(
            "INSERT INTO cards (user_id, guest_id, lexeme_id, state, due, last_review) VALUES "
            "(:u, NULL, 'sw.asante', '{}', now(), :early), "
            "(NULL, :g, 'sw.asante', '{}', now(), :late)"
        ),
        {"u": user.id, "g": guest.id, "early": early, "late": late},
    )
    user_card = db.scalar(text("SELECT id FROM cards WHERE user_id = :u"), {"u": user.id})
    db.execute(text("INSERT INTO review_logs (card_id, rating) VALUES (:c, 3)"), {"c": user_card})
    db.execute(
        text(
            "INSERT INTO enrolments (user_id, guest_id, lang, goal, daily_min) VALUES "
            "(:u, NULL, 'sw', 'work', 15), (NULL, :g, 'sw', 'travel', 5), "
            "(NULL, :g, 'ki', 'family', 10)"
        ),
        {"u": user.id, "g": guest.id},
    )
    db.add(
        MagicLink(
            token_hash=__import__("hashlib").sha256(b"conflict-token-0123456789").hexdigest(),
            email="conflict@example.com",
            guest_id=guest.id,
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
    )
    db.commit()

    res = new_client().post("/v1/auth/verify", json={"token": "conflict-token-0123456789"})
    assert res.status_code == 200, res.text
    db.expire_all()
    cards = db.execute(
        text("SELECT id, last_review FROM cards WHERE user_id = :u"), {"u": user.id}
    ).all()
    assert len(cards) == 1 and cards[0][1] == late  # the guest's later card won
    logs = db.scalar(
        text("SELECT count(*) FROM review_logs WHERE card_id = :c"), {"c": cards[0][0]}
    )
    assert logs == 1  # the loser's review log moved to the winner
    enrolments: dict[str, str] = dict(
        db.execute(
            text("SELECT lang, goal FROM enrolments WHERE user_id = :u"), {"u": user.id}
        ).all()
    )
    assert enrolments == {"sw": "work", "ki": "family"}  # user's sw kept, guest's ki moved


# ───────────── the attempts trigger stays strict ─────────────


def test_trigger_only_allows_pure_reowning_while_merging(engine: Engine, db: Session) -> None:
    guest = Guest()
    user = User(email="trigger@example.com")
    db.add_all([guest, user])
    db.flush()
    db.execute(
        text(
            "INSERT INTO attempts (guest_id, item_id, item_revision, context, answer, verdict) "
            "VALUES (:g, 'sw.u01.l01.i01', 1, 'lesson', '{}', 'incorrect')"
        ),
        {"g": guest.id},
    )
    db.commit()
    p = {"g": guest.id, "u": user.id}
    cases = [
        ("", "UPDATE attempts SET user_id = :u, guest_id = NULL WHERE guest_id = :g"),
        (
            "SET LOCAL tamka.merging = 'on';",
            "UPDATE attempts SET user_id = :u, guest_id = NULL, verdict = 'correct' "
            "WHERE guest_id = :g",
        ),
        (
            "SET LOCAL tamka.merging = 'on';",
            "UPDATE attempts SET verdict = 'correct' WHERE guest_id = :g",
        ),
        ("SET LOCAL tamka.merging = 'on';", "DELETE FROM attempts WHERE guest_id = :g"),
    ]
    for prelude, stmt in cases:
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as conn:
            if prelude:
                conn.execute(text(prelude))
            conn.execute(text(stmt), p)
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL tamka.merging = 'on'"))
        conn.execute(
            text("UPDATE attempts SET user_id = :u, guest_id = NULL WHERE guest_id = :g"), p
        )


# ───────────── logout ─────────────


def test_logout_clears_the_session(new_client: Any, outbox: Path) -> None:
    guest = as_guest(new_client())
    request_link(guest, "bye@example.com")
    guest.post("/v1/auth/verify", json={"token": token_of(latest_link(outbox))})
    guest.headers["X-CSRF-Token"] = guest.cookies["tamka_csrf"]
    assert guest.post("/v1/auth/logout").status_code == 204
    assert guest.get("/v1/me").status_code == 401


# ───────────── providers ─────────────


def test_resend_sender_posts_the_message() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "email_123"})

    sender = ResendSender(
        "re_test", "Tamka <hi@tamka.test>", httpx.Client(transport=httpx.MockTransport(handler))
    )
    sender.send(magic_link_email("a@example.com", "http://web.test/auth/callback?token=t"))
    assert str(seen[0].url) == RESEND_URL
    assert seen[0].headers["authorization"] == "Bearer re_test"
    body = json.loads(seen[0].content)
    assert body["to"] == ["a@example.com"] and body["from"] == "Tamka <hi@tamka.test>"
    assert "http://web.test/auth/callback?token=t" in body["html"]


def test_resend_errors_and_provider_selection(tmp_path: Path) -> None:
    failing = ResendSender(
        "re_test",
        "x@tamka.test",
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
    )
    with pytest.raises(EmailError):
        failing.send(magic_link_email("a@example.com", "http://x"))
    with pytest.raises(EmailError, match="RESEND_API_KEY"):
        get_email_sender(Settings(email_provider="resend", resend_api_key=None))
    assert isinstance(get_email_sender(Settings(email_outbox_dir=str(tmp_path))), ConsoleSender)


def _request(peer: str, xff: str | None) -> Request:
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    return Request({"type": "http", "client": (peer, 1234), "headers": headers})


def test_client_ip_behind_trusted_proxies() -> None:
    # No trusted proxies: the header is ignored (anyone can send it).
    assert client_ip(_request("10.0.0.5", "203.0.113.9"), 0) == "10.0.0.5"
    # One trusted proxy (the Next server): the last entry is the learner.
    assert client_ip(_request("10.0.0.5", "203.0.113.9"), 1) == "203.0.113.9"
    # A spoofed entry on the left is ignored.
    assert client_ip(_request("10.0.0.5", "6.6.6.6, 203.0.113.9"), 1) == "203.0.113.9"
    # Two proxies (load balancer + Next): count from the right.
    assert client_ip(_request("10.0.0.5", "203.0.113.9, 10.0.0.2"), 2) == "203.0.113.9"
    # Fewer entries than hops: fall back to the peer.
    assert client_ip(_request("10.0.0.5", None), 1) == "10.0.0.5"


def test_magic_link_limit_is_configurable(engine: Engine, outbox: Path) -> None:
    settings = Settings(
        session_secret=SECRET,
        email_provider="console",
        email_outbox_dir=str(outbox),
        magic_link_per_hour=2,
    )
    app = create_app()

    def session() -> Iterator[Session]:
        with Session(engine, expire_on_commit=False) as db:
            yield db

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_settings] = lambda: settings
    guest = as_guest(TestClient(app))
    assert [request_link(guest, "cfg@example.com").status_code for _ in range(3)] == [204, 204, 429]
