"""A-01: the owner's admin console API (/v1/admin/*). Admins only, on every route."""

import logging
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.orm import Session

from tamka.admin import api as admin_api
from tamka.admin import ops
from tamka.admin.__main__ import grant, heartbeat, revoke
from tamka.admin.audio import TranscodeResult
from tamka.admin.schemas import GrantIn, RevokeIn
from tamka.auth.email import Email, EmailError
from tamka.auth.grants import RoleError, check_admin_removal
from tamka.auth.session import Learner, encode_session
from tamka.core.db import get_session
from tamka.core.settings import Settings, get_settings
from tamka.main import create_app
from tamka.models import (
    AudioAsset,
    AudioSource,
    DecisionKind,
    EvalRun,
    Item,
    Lesson,
    Lexeme,
    MagicLink,
    OpsHeartbeat,
    ReviewDecision,
    ReviewerInterest,
    ReviewerLanguage,
    ReviewTask,
    RoleEvent,
    TaskKind,
    TrustStatus,
    Unit,
    User,
    UserRole,
    UserRoleGrant,
    WordProbeRun,
)
from tamka.storage import InMemoryObjectStore, get_object_store
from tamka.trust import emails
from tamka.voice.clips import best_audio_by_item, item_audio_text
from tamka.voice.transcode import get_transcoder
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.fakes import fake_transcode
from tests.test_lessons_api import SECRET

SHA = "0123456789abcdef0123456789abcdef01234567"
WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 200
VERIFIED_AUDIO = "sw.u01.l01.i01"  # verified choose_meaning with audio

# Every admin route, with a valid body for the writes.
ROUTES: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", "/v1/admin/status", None),
    ("GET", "/v1/admin/overview", None),
    ("GET", "/v1/admin/people", None),
    ("POST", "/v1/admin/roles/grant", {"email": "x@example.com", "role": "admin"}),
    ("POST", "/v1/admin/roles/revoke", {"user_id": str(uuid.uuid4()), "role": "admin"}),
    ("GET", "/v1/admin/role-events", None),
    ("GET", "/v1/admin/reviewers", None),
    ("GET", "/v1/admin/audio", None),
    ("POST", "/v1/admin/audio/transcode", {"limit": 1}),
    ("POST", "/v1/admin/audio/studio-import", {}),  # R-11 (the body is a zip there)
]


# ───────────── pure checks (no database) ─────────────


def test_grant_and_revoke_bodies_are_normalised_and_checked() -> None:
    body = GrantIn(email="  Wanjiru@Example.COM ", role="lead", lang="sw", dialect=" nandi ")
    assert (body.email, body.dialect) == ("wanjiru@example.com", "nandi")
    assert GrantIn(email="a@b.co", role="admin").dialect == "standard"
    for bad in ({"email": "not-an-email"}, {"dialect": "a;b"}, {"role": "owner"}):
        with pytest.raises(ValueError):
            GrantIn.model_validate({"email": "a@b.co", "role": "reviewer", "lang": "sw", **bad})
    assert RevokeIn(user_id=uuid.uuid4(), role="reviewer").dialect is None


def test_transcode_results_read_like_the_cli() -> None:
    clip = uuid.UUID(int=1)
    done = TranscodeResult(clip, "transcoded", "a.webm", "a.opus", 10, 4)
    assert done.line() == f"transcoded {clip} a.webm (10 B) -> a.opus (4 B)"
    would = TranscodeResult(clip, "would_transcode", "a.webm", "a.opus", 10, 4)
    assert would.line().startswith("would transcode ")
    assert TranscodeResult(clip, "skipped", "a.webm", reason="object_missing").line() == (
        f"skip {clip} a.webm: object missing or unreadable"
    )
    assert (
        TranscodeResult(clip, "skipped", "a.webm", reason="invalid_audio")
        .line()
        .endswith(": invalid_audio")
    )


# ───────────── database fixtures ─────────────

pytestmark_db = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_admin_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_admin", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


@pytest.fixture
def store() -> InMemoryObjectStore:
    return InMemoryObjectStore()


class Clients:
    def __init__(self, engine: Engine, db: Session, store: InMemoryObjectStore) -> None:
        self.engine, self.db, self.store = engine, db, store
        self.settings = Settings(session_secret=SECRET, tag=SHA)

    def app(self) -> TestClient:
        app = create_app()

        def session() -> Iterator[Session]:
            with Session(self.engine, expire_on_commit=False) as s:
                yield s

        app.dependency_overrides[get_session] = session
        app.dependency_overrides[get_settings] = lambda: self.settings
        app.dependency_overrides[get_object_store] = lambda: self.store
        app.dependency_overrides[get_transcoder] = lambda: fake_transcode
        return TestClient(app)

    def user(self, email: str, *langs: str, lead: bool = False, admin: bool = False) -> TestClient:
        for lang in langs:
            grant(self.db, email, "reviewer", lang, "standard", lead=lead)
        if admin:
            grant(self.db, email, "admin", None, "standard")
        if not langs and not admin and user_id(self.db, email) is None:
            self.db.add(User(email=email))
        self.db.commit()
        uid = user_id(self.db, email)
        assert uid is not None
        c = self.app()
        c.cookies.set(
            "tamka_session", encode_session(Learner("user", uid), Settings(session_secret=SECRET))
        )
        c.cookies.set("tamka_csrf", "csrf-token")
        c.headers["X-CSRF-Token"] = "csrf-token"
        return c


@pytest.fixture
def clients(engine: Engine, db: Session, store: InMemoryObjectStore) -> Clients:
    return Clients(engine, db, store)


def user_id(db: Session, email: str) -> Any:
    return db.scalar(select(User.id).where(User.email == email))


def events(db: Session) -> list[RoleEvent]:
    db.expire_all()
    return list(db.scalars(select(RoleEvent).order_by(RoleEvent.id)))


def call(c: TestClient, method: str, path: str, body: dict[str, Any] | None) -> Any:
    return c.post(path, json=body) if method == "POST" else c.get(path)


# ───────────── who gets in ─────────────


@pytestmark_db
def test_every_admin_route_is_for_admins_only(clients: Clients) -> None:
    nobody = clients.app()
    learner = clients.user("learner@example.com")
    reviewer = clients.user("plain@example.com", "sw")
    lead = clients.user("lead@example.com", "sw", lead=True)
    admin = clients.user("owner@example.com", admin=True)
    for method, path, body in ROUTES:
        assert call(nobody, method, path, body).status_code == 401, path
        for who in (learner, reviewer, lead):
            res = call(who, method, path, body)
            assert (res.status_code, res.json()["error"]["code"]) == (403, "forbidden_role"), path
        if method == "GET":
            assert admin.get(path).status_code == 200, path
    # Writes need the CSRF header, admin or not.
    admin.headers.pop("X-CSRF-Token")
    for method, path, body in ROUTES:
        if method == "POST":
            res = admin.post(path, json=body)
            assert res.json()["error"]["code"] == "csrf_failed", path


@pytestmark_db
def test_status_shows_whats_deployed_and_nothing_else(clients: Clients, db: Session) -> None:
    admin = clients.user("owner@example.com", admin=True)
    got = admin.get("/v1/admin/status").json()
    assert got["git_sha"] == SHA and got["env"] == clients.settings.env and got["version"]
    assert got["migration"] and got["latest_eval_run"] is None and got["latest_probe_run"] is None
    t0 = datetime(2026, 11, 24, 12, tzinfo=UTC)
    old = t0 - timedelta(days=1)
    for run_id, sha, at in (("run-old", "a" * 40, old), ("run-new", "b" * 40, t0)):
        db.add(EvalRun(id=run_id, config={}, git_sha=sha, sets_manifest_sha="m", created_at=at))
    db.add(WordProbeRun(id="probe-1", created_at=t0, model="claude-haiku-5-5", record={}))
    db.commit()
    got = admin.get("/v1/admin/status").json()
    assert got["latest_eval_run"]["id"] == "run-new"
    probe = got["latest_probe_run"]
    assert (probe["id"], probe["model"]) == ("probe-1", "claude-haiku-5-5")
    assert datetime.fromisoformat(probe["created_at"]) == t0
    assert set(got) == {
        "version", "env", "git_sha", "migration", "latest_eval_run", "latest_probe_run",
        "jobs", "stale_after_hours", "checked_at",  # C-01 (A8): the nightly jobs
    }  # fmt: skip
    clients.settings = Settings(session_secret=SECRET, tag="main; rm -rf /")
    assert admin.get("/v1/admin/status").json()["git_sha"] is None  # only a hex sha is shown


# ───────────── overview ─────────────


def lang_of(rows: list[dict[str, Any]], code: str) -> dict[str, Any]:
    return next(r for r in rows if r["code"] == code)


@pytestmark_db
def test_overview_counts_content_per_language(clients: Clients, db: Session) -> None:
    admin = clients.user("owner@example.com", admin=True)
    clients.user("lead@example.com", "sw", lead=True)
    clients.user("r@example.com", "sw")
    rows = admin.get("/v1/admin/overview").json()["languages"]
    # Core (by name: Gĩkũyũ, Kiswahili in the fixture), then beta, then coming soon.
    assert [r["code"] for r in rows] == ["ki", "sw", "kln-nandi", "en-KE", "sheng"]
    sw = lang_of(rows, "sw")

    lexemes = dict(
        db.execute(
            select(Lexeme.trust, func.count()).where(Lexeme.lang == "sw").group_by(Lexeme.trust)
        ).all()
    )
    assert sw["lexemes"] == {t.value: lexemes.get(t, 0) for t in TrustStatus}
    items = dict(
        db.execute(
            select(Item.trust, func.count())
            .join(Lesson, Lesson.id == Item.lesson_id)
            .join(Unit, Unit.id == Lesson.unit_id)
            .where(Unit.lang == "sw")
            .group_by(Item.trust)
        ).all()
    )
    assert sw["items"] == {t.value: items.get(t, 0) for t in TrustStatus}
    open_items = db.scalar(
        select(func.count()).where(
            ReviewTask.lang == "sw", ReviewTask.status == "open", ReviewTask.item_id.is_not(None)
        )
    )
    open_words = db.scalar(
        select(func.count()).where(
            ReviewTask.lang == "sw", ReviewTask.status == "open", ReviewTask.lexeme_id.is_not(None)
        )
    )
    assert sw["open_tasks"] == {"items": open_items, "words": open_words}
    assert sw["reviewers"] == {"leads": 1, "regular": 1}
    assert (sw["decisions_7d"], sw["applications"], sw["pending_candidates"]) == (0, 0, 0)

    # Audio: the lesson rule (native > approved synthetic > none) over verified items with audio.
    verified = db.scalars(
        select(Item)
        .join(Lesson, Lesson.id == Item.lesson_id)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(Unit.lang == "sw", Item.trust == TrustStatus.verified)
    ).all()
    audible = [i.id for i in verified if item_audio_text(i) is not None]
    assert VERIFIED_AUDIO in audible
    best = best_audio_by_item(db, audible, native_only=False)
    native = {i for i, a in best.items() if a.source is AudioSource.native}
    assert sw["audio"]["needs_audio"] == len(audible)
    assert sw["audio"]["native"] == len(native)
    assert sum(sw["audio"][k] for k in ("native", "synthetic", "none")) == len(audible)

    # A decision (skips don't count), a sign-up, an AI candidate word and a native clip.
    task, other = db.scalars(
        select(ReviewTask).where(ReviewTask.lang == "sw", ReviewTask.status == "open").limit(2)
    ).all()
    lead = user_id(db, "lead@example.com")
    db.add(ReviewDecision(task_id=task.id, reviewer_id=lead, decision=DecisionKind.reject))
    db.add(ReviewDecision(task_id=other.id, reviewer_id=lead, decision=DecisionKind.skip))
    old = datetime.now(UTC) - timedelta(days=8)
    reviewer = user_id(db, "r@example.com")
    db.add(
        ReviewDecision(
            task_id=task.id, reviewer_id=reviewer, decision=DecisionKind.approve, created_at=old
        )
    )
    db.add(ReviewerInterest(email="new@example.com", lang="sw", proficiency="native"))
    # The fixture's Kiswahili words are all verified: one becomes a pending AI candidate (P3).
    word = db.scalars(select(Lexeme).where(Lexeme.lang == "sw").order_by(Lexeme.id)).first()
    assert word is not None
    word.trust = TrustStatus.pending_review
    word.sources = [*word.sources, "ai-candidate"]
    silent = next((i for i in audible if i not in native), None)
    if silent is not None:  # a native recording for an item that had none
        db.add(
            AudioAsset(
                item_id=silent,
                source=AudioSource.native,
                storage_key=f"audio/sw/{silent}/native-{'c' * 12}.opus",
                sha256="c" * 64,
            )
        )
    db.commit()
    sw = lang_of(admin.get("/v1/admin/overview").json()["languages"], "sw")
    assert (sw["decisions_7d"], sw["applications"], sw["pending_candidates"]) == (1, 1, 1)
    assert sw["audio"]["native"] == len(native) + (silent is not None)


# ───────────── people and roles ─────────────


@pytestmark_db
def test_people_lists_role_holders_and_finds_anyone_by_email(clients: Clients, db: Session) -> None:
    admin = clients.user("owner@example.com", admin=True)
    clients.user("lead@example.com", "sw", lead=True)
    clients.user("nandi@example.com", "kln-nandi")
    clients.user("learner_one@example.com")
    page = admin.get("/v1/admin/people").json()
    emails = [p["email"] for p in page["people"]]
    assert emails == ["owner@example.com", "lead@example.com", "nandi@example.com"]  # admins first
    assert page["total"] == 3 and page["limit"] == 50 and page["offset"] == 0
    me, lead = page["people"][0], page["people"][1]
    assert me["you"] and me["roles"] == ["admin"] and not lead["you"]
    assert lead["roles"] == ["reviewer"]
    assert lead["languages"] == [
        {"lang": "sw", "dialect": "standard", "is_lead": True, "area": None}
    ]

    found = admin.get("/v1/admin/people", params={"q": "LEARNER_"}).json()
    assert [p["email"] for p in found["people"]] == ["learner_one@example.com"]
    assert found["people"][0]["roles"] == []
    # % and _ are literal: "_one" matches only an underscore, "%" matches nothing special.
    assert admin.get("/v1/admin/people", params={"q": "%"}).json()["total"] == 0
    leads = admin.get("/v1/admin/people", params={"role": "lead"}).json()["people"]
    assert [p["email"] for p in leads] == ["lead@example.com"]
    nandi = admin.get("/v1/admin/people", params={"lang": "kln-nandi"}).json()["people"]
    assert [p["email"] for p in nandi] == ["nandi@example.com"]
    second = admin.get("/v1/admin/people", params={"limit": 1, "offset": 1}).json()
    assert [p["email"] for p in second["people"]] == ["lead@example.com"]
    assert second["total"] == 3
    assert admin.get("/v1/admin/people", params={"limit": 500}).status_code == 400


@pytestmark_db
def test_an_admin_grants_a_lead_and_the_audit_log_shows_it(clients: Clients, db: Session) -> None:
    admin = clients.user("owner@example.com", admin=True)
    clients.user("wanjiru@example.com")  # a learner
    res = admin.post(
        "/v1/admin/roles/grant",
        json={"email": "Wanjiru@Example.com", "role": "lead", "lang": "kln-nandi"},
    )
    assert res.status_code == 200, res.text
    out = res.json()
    assert (out["changed"], out["created_account"]) == (True, False)
    assert out["person"]["roles"] == ["reviewer"]
    assert out["person"]["languages"] == [
        {"lang": "kln-nandi", "dialect": "standard", "is_lead": True, "area": None}
    ]
    me, who = user_id(db, "owner@example.com"), user_id(db, "wanjiru@example.com")
    granted = [(e.event, e.role, e.lang, e.user_id, e.actor_id) for e in events(db)][-1]
    assert granted == ("granted", "lead", "kln-nandi", who, me)

    # The same grant again changes nothing and logs nothing.
    n = len(events(db))
    again = admin.post(
        "/v1/admin/roles/grant",
        json={"email": "wanjiru@example.com", "role": "lead", "lang": "kln-nandi"},
    ).json()
    assert again["changed"] is False and len(events(db)) == n

    log = admin.get("/v1/admin/role-events", params={"lang": "kln-nandi"}).json()
    newest = log["events"][0]
    assert (newest["event"], newest["role"], newest["lang"]) == ("granted", "lead", "kln-nandi")
    assert newest["user"] == {"id": str(who), "email": "wanjiru@example.com", "deleted": False}
    assert newest["actor"] == {"id": str(me), "email": "owner@example.com", "deleted": False}
    # Taken by the reviewer desk and the queue at once.
    assert db.get(ReviewerLanguage, (who, "kln-nandi", "standard")) is not None


@pytestmark_db
def test_grant_creates_an_account_and_checks_its_input(clients: Clients, db: Session) -> None:
    admin = clients.user("owner@example.com", admin=True)
    out = admin.post(
        "/v1/admin/roles/grant",
        json={"email": "new@example.com", "role": "reviewer", "lang": "sw", "dialect": "standard"},
    ).json()
    assert out["created_account"] is True and out["person"]["email"] == "new@example.com"
    bad_dialect = {"email": "a@b.co", "role": "reviewer", "lang": "sw", "dialect": "<b>"}
    cases = [
        ({"email": "new@example.com", "role": "reviewer"}, 400, "language_required"),
        ({"email": "new@example.com", "role": "lead", "lang": "xx"}, 404, "language_not_found"),
        ({"email": "nope", "role": "admin"}, 400, "validation_error"),
        (bad_dialect, 400, "validation_error"),
        ({"email": "a@b.co", "role": "owner"}, 400, "validation_error"),
        ({"email": "b@b.co", "role": "lead", "lang": "xx"}, 404, "language_not_found"),
    ]
    for body, status, code in cases:
        res = admin.post("/v1/admin/roles/grant", json=body)
        assert (res.status_code, res.json()["error"]["code"]) == (status, code), body
    for email in ("a@b.co", "b@b.co"):
        assert user_id(db, email) is None  # a refused grant creates no account


@pytestmark_db
def test_revoke_follows_the_cli_rules(clients: Clients, db: Session) -> None:
    admin = clients.user("owner@example.com", admin=True)
    clients.user("lead@example.com", "sw", "kln-nandi", lead=True)
    who = str(user_id(db, "lead@example.com"))

    def revoke_api(**body: Any) -> Any:
        return admin.post("/v1/admin/roles/revoke", json={"user_id": who, **body})

    out = revoke_api(role="lead", lang="sw").json()
    assert out["changed"] and out["person"]["languages"] == [
        {"lang": "kln-nandi", "dialect": "standard", "is_lead": True, "area": None},
        {"lang": "sw", "dialect": "standard", "is_lead": False, "area": None},
    ]
    assert revoke_api(role="lead", lang="sw").json()["changed"] is False  # not a lead any more
    out = revoke_api(role="reviewer", lang="kln-nandi").json()
    assert out["person"]["roles"] == ["reviewer"]  # Kiswahili is left: the role stays
    assert out["role_removed"] is False
    assert [x["lang"] for x in out["person"]["languages"]] == ["sw"]
    out = revoke_api(role="reviewer").json()
    assert out["person"]["roles"] == [] and out["person"]["languages"] == []
    assert revoke_api(role="lead").json()["error"]["code"] == "language_required"
    rows = [(e.event, e.role, e.lang) for e in events(db) if e.actor_id is not None]
    assert rows == [
        ("revoked", "lead", "sw"),
        ("revoked", "reviewer", "kln-nandi"),
        ("revoked", "reviewer", None),
    ]
    missing = admin.post(
        "/v1/admin/roles/revoke", json={"user_id": str(uuid.uuid4()), "role": "admin"}
    )
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "user_not_found")


@pytestmark_db
def test_removing_the_last_language_removes_the_reviewer_role(
    clients: Clients, db: Session
) -> None:
    """A7 (C-01): no reviewer is left with an empty queue; console and CLI log both changes."""
    admin = clients.user("owner@example.com", admin=True)
    clients.user("one@example.com", "sw")
    who = user_id(db, "one@example.com")
    out = admin.post(
        "/v1/admin/roles/revoke", json={"user_id": str(who), "role": "reviewer", "lang": "sw"}
    ).json()
    assert (out["changed"], out["role_removed"]) == (True, True)
    assert out["person"]["roles"] == [] and out["person"]["languages"] == []
    assert db.get(UserRoleGrant, (who, UserRole.reviewer)) is None
    logged = [(e.event, e.role, e.lang) for e in events(db) if e.user_id == who]
    assert logged[-2:] == [("revoked", "reviewer", "sw"), ("revoked", "reviewer", None)]

    # The CLI does the same, and says so.
    grant(db, "two@example.com", "reviewer", "kln-nandi", "standard")
    db.commit()
    line = revoke(db, "two@example.com", "reviewer", "kln-nandi", None)
    db.commit()
    assert "the reviewer role went too" in line
    two = user_id(db, "two@example.com")
    assert db.get(UserRoleGrant, (two, UserRole.reviewer)) is None
    cli = [(e.event, e.role, e.lang, e.actor_id) for e in events(db) if e.user_id == two]
    assert cli[-2:] == [
        ("revoked", "reviewer", "kln-nandi", None),
        ("revoked", "reviewer", None, None),
    ]
    # An admin who reviewed one language keeps their admin role.
    clients.user("both@example.com", "sw", admin=True)
    both = user_id(db, "both@example.com")
    out = admin.post(
        "/v1/admin/roles/revoke", json={"user_id": str(both), "role": "reviewer", "lang": "sw"}
    ).json()
    assert out["role_removed"] is True and out["person"]["roles"] == ["admin"]


@pytestmark_db
def test_admins_keep_their_own_role_and_tamka_keeps_one_admin(
    clients: Clients, db: Session
) -> None:
    owner = clients.user("owner@example.com", admin=True)
    me = str(user_id(db, "owner@example.com"))
    res = owner.post("/v1/admin/roles/revoke", json={"user_id": me, "role": "admin"})
    assert (res.status_code, res.json()["error"]["code"]) == (403, "own_admin")
    # A second admin can be made and removed again.
    other = owner.post("/v1/admin/roles/grant", json={"email": "two@example.com", "role": "admin"})
    two = other.json()["person"]["id"]
    second = clients.user("two@example.com")
    ok = owner.post("/v1/admin/roles/revoke", json={"user_id": two, "role": "admin"})
    assert ok.status_code == 200 and ok.json()["person"]["roles"] == []
    # ... and is locked out at once.
    back = second.post("/v1/admin/roles/revoke", json={"user_id": me, "role": "admin"})
    assert back.json()["error"]["code"] == "forbidden_role"
    # The last admin can't go, even from the CLI.
    owner_row = db.get(User, uuid.UUID(me))
    assert owner_row is not None
    with pytest.raises(RoleError) as err:
        check_admin_removal(db, owner_row, actor_id=None)
    assert err.value.code == "last_admin"
    db.rollback()
    with pytest.raises(SystemExit, match="last admin"):
        revoke(db, "owner@example.com", "admin", None, None)
    db.rollback()
    assert db.get(UserRoleGrant, (uuid.UUID(me), UserRole.admin)) is not None


# ───────────── a grant emails a sign-in link (A6, C-01) ─────────────


def capture(monkeypatch: pytest.MonkeyPatch) -> list[Email]:
    got: list[Email] = []

    class Sender:
        def send(self, email: Email) -> None:
            got.append(email)

    monkeypatch.setattr(emails, "get_email_sender", lambda settings: Sender())
    return got


@pytestmark_db
def test_a_grant_emails_a_sign_in_link_unless_unticked(
    clients: Clients, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = capture(monkeypatch)
    admin = clients.user("owner@example.com", admin=True)
    res = admin.post(
        "/v1/admin/roles/grant",
        json={"email": "new-reviewer@example.com", "role": "reviewer", "lang": "kln-nandi"},
    )
    assert res.status_code == 200, res.text
    assert (res.json()["changed"], res.json()["emailed"]) == (True, True)
    [mail] = sent
    assert mail.to == "new-reviewer@example.com"
    assert mail.subject == "You can now review Nandi on Tamka"
    assert "new-reviewer" not in mail.subject
    assert "72 hours" in mail.text and mail.link and mail.link in mail.text
    assert mail.link.startswith("http://localhost:3000/auth/callback?token=")
    assert "next=%2Freviewer%3Fwelcome%3D1" in mail.link
    # The link is a 72-hour sign-in link for that address.
    link = db.scalars(select(MagicLink).where(MagicLink.email == "new-reviewer@example.com")).one()
    left = link.expires_at - datetime.now(UTC)
    assert timedelta(hours=71) < left <= timedelta(hours=72)
    granted = [e for e in events(db) if e.event == "granted"][-1]
    assert (granted.role, granted.lang, granted.emailed) == ("reviewer", "kln-nandi", True)

    # A lead and an admin get their own words; the admin's link opens the console.
    admin.post(
        "/v1/admin/roles/grant",
        json={"email": "new-reviewer@example.com", "role": "lead", "lang": "kln-nandi"},
    )
    assert "lead reviewer for Nandi" in sent[-1].text
    admin.post("/v1/admin/roles/grant", json={"email": "second@example.com", "role": "admin"})
    assert sent[-1].subject == "You're now an admin on Tamka"
    assert sent[-1].link is not None and "next=%2Fadmin" in sent[-1].link

    # Nothing changed: no email. Unticked: no email, and the event says so.
    n = len(sent)
    again = admin.post(
        "/v1/admin/roles/grant",
        json={"email": "new-reviewer@example.com", "role": "reviewer", "lang": "kln-nandi"},
    ).json()
    assert (again["changed"], again["emailed"]) == (False, None) and len(sent) == n
    quiet = admin.post(
        "/v1/admin/roles/grant",
        json={"email": "quiet@example.com", "role": "reviewer", "lang": "sw", "send_email": False},
    ).json()
    assert (quiet["changed"], quiet["emailed"]) == (True, None) and len(sent) == n
    assert [e for e in events(db) if e.event == "granted"][-1].emailed is False


@pytestmark_db
def test_a_failed_grant_email_keeps_the_grant(
    clients: Clients, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken:
        def send(self, email: Email) -> None:
            raise EmailError("Resend returned 500")

    monkeypatch.setattr(emails, "get_email_sender", lambda settings: Broken())
    admin = clients.user("owner@example.com", admin=True)
    out = admin.post(
        "/v1/admin/roles/grant", json={"email": "x@example.com", "role": "reviewer", "lang": "sw"}
    ).json()
    assert (out["changed"], out["emailed"]) == (True, False)
    assert out["person"]["roles"] == ["reviewer"]
    assert [e for e in events(db) if e.event == "granted"][-1].emailed is False


@pytestmark_db
def test_a_closed_account_gets_no_grant_email(
    clients: Clients, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = capture(monkeypatch)
    admin = clients.user("owner@example.com", admin=True)
    now = datetime.now(UTC)
    db.add(
        User(
            email="closing@example.com",
            deletion_requested_at=now,
            deletion_due_at=now + timedelta(days=30),
        )
    )
    db.commit()
    out = admin.post(
        "/v1/admin/roles/grant",
        json={"email": "closing@example.com", "role": "reviewer", "lang": "sw"},
    ).json()
    assert (out["changed"], out["emailed"]) == (True, None) and sent == []


# ───────────── ops heartbeats (A8, C-01) ─────────────


def job(status: dict[str, Any], name: str) -> dict[str, Any]:
    return next(j for j in status["jobs"] if j["job"] == name)


@pytestmark_db
def test_status_shows_when_the_nightly_jobs_last_reported(clients: Clients, db: Session) -> None:
    admin = clients.user("owner@example.com", admin=True)
    got = admin.get("/v1/admin/status").json()
    assert got["stale_after_hours"] == 36
    for name in ("backup", "export"):
        never = job(got, name)
        assert never["last_run_at"] is None and never["stale"] is True
        assert never["hours_since_ok"] is None

    now = datetime.now(UTC)
    ops.record(db, "backup", True, "database + audio snapshot", at=now - timedelta(hours=5))
    ops.record(db, "export", True, "committed 0123abc", at=now - timedelta(hours=40))
    ops.record(db, "export", False, "failed at: Export on staging", at=now - timedelta(hours=2))
    db.commit()
    got = admin.get("/v1/admin/status").json()
    backup, export = job(got, "backup"), job(got, "export")
    assert (backup["last_ok"], backup["stale"], backup["hours_since_ok"]) == (True, False, 5)
    assert backup["detail"] == "database + audio snapshot"
    # The newest export failed and the last good one is 40 hours old: red.
    assert (export["last_ok"], export["stale"], export["hours_since_ok"]) == (False, True, 40)
    assert export["detail"] == "failed at: Export on staging"
    assert datetime.fromisoformat(export["last_ok_at"]) < datetime.fromisoformat(
        export["last_run_at"]
    )


@pytestmark_db
def test_the_heartbeat_cli_scrubs_and_prunes(db: Session) -> None:
    line = heartbeat(db, "backup", "ok", "sent to ops@example.com from 203.0.113.9 " + "x" * 300)
    db.commit()
    assert line.startswith("recorded backup ok at ")
    row = db.scalars(select(OpsHeartbeat).order_by(OpsHeartbeat.id.desc())).first()
    assert row is not None and row.ok is True and row.detail is not None
    assert "@" not in row.detail and "203.0.113.9" not in row.detail
    assert len(row.detail) <= 200
    old = datetime.now(UTC) - timedelta(days=91)
    ops.record(db, "export", True, None, at=old)
    db.commit()
    ops.record(db, "export", False, "  ")  # a new report prunes the old one; blank → None
    db.commit()
    kept = list(db.scalars(select(OpsHeartbeat).where(OpsHeartbeat.job == "export")))
    assert [(r.ok, r.detail) for r in kept] == [(False, None)]
    with pytest.raises(ValueError):
        ops.record(db, "deploy", True, None)


@pytestmark_db
def test_the_audit_log_filters_and_pages(clients: Clients, db: Session) -> None:
    admin = clients.user("owner@example.com", admin=True)
    for i in range(5):
        grant(db, f"r{i}@example.com", "reviewer", "sw" if i % 2 else "kln-nandi", "standard")
    revoke(db, "r1@example.com", "reviewer", "sw", None)
    db.commit()
    everything = admin.get("/v1/admin/role-events", params={"limit": 200}).json()
    ids = [e["id"] for e in everything["events"]]
    assert ids == sorted(ids, reverse=True) and everything["next_before"] is None
    cli = [e for e in everything["events"] if e["lang"] == "sw"]
    assert all(e["actor"] is None for e in cli)  # the CLI
    page = admin.get("/v1/admin/role-events", params={"limit": 2}).json()
    assert len(page["events"]) == 2 and page["next_before"] == page["events"][-1]["id"]
    rest = admin.get(
        "/v1/admin/role-events", params={"limit": 200, "before": page["next_before"]}
    ).json()
    assert [e["id"] for e in page["events"] + rest["events"]] == ids
    revoked = admin.get("/v1/admin/role-events", params={"event": "revoked", "lang": "sw"}).json()
    assert [(e["event"], e["user"]["email"]) for e in revoked["events"]] == [
        ("revoked", "r1@example.com")
    ]
    nandi = admin.get("/v1/admin/role-events", params={"lang": "kln-nandi", "role": "reviewer"})
    assert {e["lang"] for e in nandi.json()["events"]} == {"kln-nandi"}
    assert admin.get("/v1/admin/role-events", params={"event": "deleted"}).status_code == 400


@pytestmark_db
def test_no_email_reaches_the_logs(clients: Clients, caplog: pytest.LogCaptureFixture) -> None:
    admin = clients.user("owner@example.com", admin=True)
    with caplog.at_level(logging.DEBUG):
        admin.get("/v1/admin/people", params={"q": "secret-person@example.com"})
        admin.post(
            "/v1/admin/roles/grant",
            json={"email": "secret-person@example.com", "role": "reviewer", "lang": "sw"},
        )
    ours = [r for r in caplog.records if r.name.startswith("tamka")]
    assert ours, "the access log runs"
    assert not any("secret-person" in f"{r.getMessage()} {r.__dict__}" for r in ours)


# ───────────── reviewer quality ─────────────


@pytestmark_db
def test_reviewer_quality_reuses_the_agreement_figure(clients: Clients, db: Session) -> None:
    admin = clients.user("owner@example.com", admin=True)
    clients.user("a@example.com", "sw")
    clients.user("bee@example.com", "sw", lead=True)
    a, b = user_id(db, "a@example.com"), user_id(db, "bee@example.com")
    items = db.scalars(
        select(Item.id).where(Item.lesson_id.like("sw.%")).order_by(Item.id).limit(2)
    ).all()
    t0 = datetime(2026, 11, 1, tzinfo=UTC)

    def task(item: str) -> Any:
        row = ReviewTask(kind=TaskKind.new_content, item_id=item, lang="sw", status="resolved")
        db.add(row)
        db.flush()
        return row.id

    def decide(task_id: Any, who: Any, kind: DecisionKind, minutes: int) -> None:
        db.add(
            ReviewDecision(
                task_id=task_id,
                reviewer_id=who,
                decision=kind,
                item_revision=1,
                created_at=t0 + timedelta(minutes=minutes),
            )
        )

    first, second = task(items[0]), task(items[1])
    decide(first, a, DecisionKind.approve, 0)
    decide(first, b, DecisionKind.reject, 5)  # overturns a's approval
    decide(second, a, DecisionKind.skip, 10)  # activity, not a decision
    db.commit()
    rows = admin.get("/v1/admin/reviewers", params={"lang": "sw"}).json()["reviewers"]
    got = {
        r["email"]: (
            r["is_lead"],
            r["decisions"],
            r["approvals"],
            r["overturned"],
            datetime.fromisoformat(r["last_active"]),
        )
        for r in rows
    }
    assert got == {
        "bee@example.com": (True, 1, 0, 0, t0 + timedelta(minutes=5)),
        "a@example.com": (False, 1, 1, 1, t0 + timedelta(minutes=10)),
    }
    assert [r["email"] for r in rows] == ["bee@example.com", "a@example.com"]  # leads first
    assert admin.get("/v1/admin/reviewers", params={"lang": "ki"}).json()["reviewers"] == []


# ───────────── audio ─────────────


def old_clip(db: Session, store: InMemoryObjectStore, item_id: str = VERIFIED_AUDIO) -> uuid.UUID:
    """A reviewer recording stored as the browser made it (before P2)."""
    key = f"audio/sw/{item_id}/native-{uuid.uuid4().hex[:12]}.webm"
    store.put(key, WEBM, content_type="audio/webm")
    asset = AudioAsset(
        item_id=item_id, source=AudioSource.native, storage_key=key, sha256=uuid.uuid4().hex * 2
    )
    db.add(asset)
    db.commit()
    return asset.id


@pytestmark_db
def test_audio_lists_old_clips_and_transcodes_them_in_bounded_steps(
    clients: Clients, db: Session, store: InMemoryObjectStore
) -> None:
    admin = clients.user("owner@example.com", admin=True)
    before = admin.get("/v1/admin/audio").json()
    first, second = old_clip(db, store), old_clip(db, store)
    page = admin.get("/v1/admin/audio").json()
    assert page["not_opus"] == before["not_opus"] + 2 and page["total"] == before["total"] + 2
    listed = {c["id"]: c for c in page["old_clips"]}
    assert listed[str(first)]["format"] == "webm" and listed[str(first)]["lang"] == "sw"
    assert listed[str(first)]["target_kind"] == "item"
    natives = sum(c["clips"] for c in page["by_source"] if c["source"] == "native")
    assert natives >= 2

    dry = admin.post("/v1/admin/audio/transcode", json={"limit": 20, "dry_run": True}).json()
    assert {r["outcome"] for r in dry["results"]} == {"would_transcode"}
    assert dry["remaining"] == page["not_opus"]

    one = admin.post("/v1/admin/audio/transcode", json={"limit": 1}).json()
    assert [r["outcome"] for r in one["results"]] == ["transcoded"]
    assert one["results"][0]["new_key"].endswith(".opus")
    assert one["remaining"] == page["not_opus"] - 1
    rest = admin.post("/v1/admin/audio/transcode", json={"limit": 20}).json()
    assert one["remaining"] - rest["remaining"] == sum(
        r["outcome"] == "transcoded" for r in rest["results"]
    )
    db.expire_all()
    for clip in (first, second):
        row = db.get(AudioAsset, clip)
        assert row is not None and row.storage_key.endswith(".opus")
    # Idempotent: nothing left to do for these two.
    again = admin.post("/v1/admin/audio/transcode", json={"limit": 20}).json()
    assert all(r["id"] not in {str(first), str(second)} for r in again["results"])
    assert admin.post("/v1/admin/audio/transcode", json={"limit": 21}).status_code == 400


@pytestmark_db
def test_one_console_transcode_at_a_time(clients: Clients) -> None:
    admin = clients.user("owner@example.com", admin=True)
    assert admin_api._transcoding.acquire(blocking=False)
    try:
        res = admin.post("/v1/admin/audio/transcode", json={"limit": 1})
        assert (res.status_code, res.json()["error"]["code"]) == (409, "transcode_running")
    finally:
        admin_api._transcoding.release()
    assert admin.post("/v1/admin/audio/transcode", json={"limit": 1}).status_code == 200


@pytestmark_db
def test_missing_objects_are_skipped_not_fatal(
    clients: Clients, db: Session, store: InMemoryObjectStore
) -> None:
    admin = clients.user("owner@example.com", admin=True)
    gone = old_clip(db, store)
    row = db.get(AudioAsset, gone)
    assert row is not None
    store.delete(row.storage_key)
    out = admin.post("/v1/admin/audio/transcode", json={"limit": 20}).json()
    skipped = [r for r in out["results"] if r["id"] == str(gone)]
    assert skipped == [
        {
            "id": str(gone),
            "outcome": "skipped",
            "old_key": row.storage_key,
            "new_key": None,
            "old_bytes": None,
            "new_bytes": None,
            "reason": "object_missing",
        }
    ]
    assert out["remaining"] >= 1  # it stays listed for a person to look at
