"""M8-03: settings (and the server acting on them), Download my data, Delete account.

docs/05-API.md → Settings, Your data; docs/09 → User rights. Strict tildes changes server-side
grading (CLAUDE.md rules 4 and 8); "Native recordings only" hides approved synthetic clips on
every surface; the export holds the learner's own rows only. Deleting an account (owner,
2026-11-24) schedules it: deactivated at once, restorable by signing in for 30 days, then
finalised in place by the daily job (`retain` keeps everything, `anonymise` removes the email and
the recordings). No user row is ever deleted.
"""

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, delete, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tamka.account import deletion
from tamka.account.api import export_limiter
from tamka.account.deletion import subject_hash
from tamka.account.settings import LearnerSettings, merged, resolve
from tamka.admin.__main__ import (
    delete_account_cmd,
    finalise_deletions,
    reapply_deletion,
    restore_account_cmd,
    withdraw_voice_cmd,
)
from tamka.auth.magic import create_magic_link, merge_guest
from tamka.auth.session import Learner, encode_session
from tamka.core.db import get_session
from tamka.core.settings import Settings, get_settings
from tamka.grading import fold
from tamka.main import create_app
from tamka.models import (
    AccountDeletion,
    Attempt,
    AudioAsset,
    AudioSource,
    Card,
    Enrolment,
    ExerciseType,
    Guest,
    Item,
    MagicLink,
    Report,
    ReviewDecision,
    ReviewerInterest,
    RoleEvent,
    User,
    UserRoleGrant,
    VoiceConsent,
    VoiceEvent,
)
from tamka.storage import InMemoryObjectStore, get_object_store
from tamka.voice.clips import refresh_audio_status
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.test_admin_console import Clients
from tests.test_lessons_api import SECRET, attempt, complete, lesson_item, make_client, play
from tests.test_voice import (
    CONSENT,
    PENDING_AUDIO,
    VERIFIED_AUDIO,
    WEBM,
    as_user,
    task_for,
    upload,
)

VERIFIED_ITEM = VERIFIED_AUDIO  # sw.u01.l01.i01: verified choose_meaning with audio

# ───────────── pure (no database) ─────────────


def test_resolve_fills_defaults_and_ignores_junk() -> None:
    assert resolve({}) == LearnerSettings()
    got = resolve({"strict_tildes": True, "playback_rate": 0.6, "theme": "neon", "old_key": 1})
    assert got.strict_tildes is True
    assert (got.playback_rate, got.theme) == (1.0, "system")  # invalid values fall back


def test_merge_on_sign_in_keeps_the_accounts_choices() -> None:
    guest = {"strict_tildes": True, "playback_rate": 0.75}
    user = {"playback_rate": 1.25}
    assert merged(guest, user) == {"strict_tildes": True, "playback_rate": 1.25}


def test_subject_hash_is_stable_and_not_the_id() -> None:
    uid = uuid.uuid4()
    assert subject_hash(uid) == subject_hash(uid)
    assert str(uid) not in subject_hash(uid) and len(subject_hash(uid)) == 64


# ───────────── database fixtures ─────────────

db_only = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_account_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_account", template=template) as url:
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


@pytest.fixture(autouse=True)
def _limits() -> None:
    export_limiter.reset()


def guest_client(engine: Engine, store: InMemoryObjectStore) -> TestClient:
    c = make_client(engine, store, pending=False)
    assert c.post("/v1/session/guest").status_code == 200
    c.headers["X-CSRF-Token"] = c.cookies["tamka_csrf"]
    return c


def enrol(c: TestClient, lang: str, daily_min: int = 10) -> None:
    res = c.post(
        "/v1/enrolments",
        json={"lang": lang, "goal": "travel", "daily_min": daily_min, "level": "new"},
    )
    assert res.status_code == 200, res.text


def user_id(db: Session, email: str) -> uuid.UUID:
    db.expire_all()
    u = db.scalar(select(User).where(User.email == email))
    assert u is not None
    return u.id


def session_cookie(kind: Literal["guest", "user"], uid: uuid.UUID) -> str:
    return encode_session(Learner(kind, uid), Settings(session_secret=SECRET))


def tilde_item(db: Session) -> Item:
    items = db.scalars(
        select(Item)
        .where(Item.type == ExerciseType.listen_type, Item.lesson_id.like("ki.%"))
        .order_by(Item.id)
    ).all()
    return next(i for i in items if any(c in i.answer["accepted"][0] for c in "ĩũ"))


# ───────────── settings ─────────────


@db_only
def test_settings_defaults_and_patch(engine: Engine, store: InMemoryObjectStore) -> None:
    g = guest_client(engine, store)
    got = g.get("/v1/me/settings").json()["settings"]
    assert got == {
        "strict_tildes": False,
        "show_translations": True,
        "informal_sheng": False,
        "native_audio_only": False,
        "playback_rate": 1.0,
        "theme": "system",
        "reduce_motion": False,
        "main_lang": None,
        "daily_min": None,
    }
    res = g.patch("/v1/me/settings", json={"strict_tildes": True, "theme": "dark"})
    assert res.status_code == 200, res.text
    assert res.json()["settings"]["strict_tildes"] is True
    assert g.get("/v1/me/settings").json()["settings"]["theme"] == "dark"
    # Only what changed is stored; /me shows it.
    assert g.get("/v1/me").json()["settings"] == {"strict_tildes": True, "theme": "dark"}

    for bad in (
        {"playback_rate": 0.6},
        {"theme": "neon"},
        {"unknown": True},
        {"strict_tildes": None},
        {"daily_min": 7},
    ):
        res = g.patch("/v1/me/settings", json=bad)
        assert res.status_code == 400, bad
        assert res.json()["error"]["code"] == "validation_error", bad

    # CSRF and a session are required.
    del g.headers["X-CSRF-Token"]
    assert g.patch("/v1/me/settings", json={"strict_tildes": False}).status_code == 403
    anon = make_client(engine, store, pending=False)
    assert anon.get("/v1/me/settings").status_code == 401


@db_only
def test_main_course_and_its_own_goal(
    engine: Engine, store: InMemoryObjectStore, db: Session
) -> None:
    g = guest_client(engine, store)
    enrol(g, "sw", 5)
    enrol(g, "kln-nandi", 10)
    s = g.get("/v1/me/settings").json()["settings"]
    assert (s["main_lang"], s["daily_min"]) == ("kln-nandi", 10)  # the latest enrolment
    assert g.patch("/v1/me/settings", json={"main_lang": "ki"}).json()["error"]["code"] == (
        "language_not_enrolled"
    )
    s = g.patch("/v1/me/settings", json={"main_lang": "sw"}).json()["settings"]
    assert (s["main_lang"], s["daily_min"]) == ("sw", 5)  # the main course's own goal
    # Goals are per course now (M8-03b): PATCH /v1/enrolments/{lang}, not the settings.
    res = g.patch("/v1/me/settings", json={"daily_min": 20})
    assert (res.status_code, res.json()["error"]["code"]) == (400, "validation_error")
    assert g.patch("/v1/enrolments/sw", json={"daily_min": 20}).status_code == 200
    gid = uuid.UUID(g.get("/v1/me").json()["id"])
    db.expire_all()
    mins = dict(
        db.execute(
            select(Enrolment.lang, Enrolment.daily_min).where(Enrolment.guest_id == gid)
        ).all()
    )
    assert mins == {"sw": 20, "kln-nandi": 10}
    assert g.get("/v1/courses/sw/path").json()["stats"]["daily_min"] == 20
    s = g.patch("/v1/me/settings", json={"main_lang": None}).json()["settings"]
    assert s["main_lang"] == "kln-nandi"


@db_only
def test_strict_tildes_changes_server_grading(
    engine: Engine, store: InMemoryObjectStore, db: Session
) -> None:
    item = tilde_item(db)
    expected = item.answer["accepted"][0]
    g = guest_client(engine, store)
    dto = lesson_item(g, item.id)
    assert attempt(g, dto, {"text": fold(expected)}).json()["verdict"] == "almost"

    assert g.patch("/v1/me/settings", json={"strict_tildes": True}).status_code == 200
    strict = attempt(g, dto, {"text": fold(expected)}).json()
    assert strict["verdict"] == "incorrect"
    assert attempt(g, dto, {"text": expected}).json()["verdict"] == "correct"
    # The offline answer key says strict too, so provisional grading agrees with the server.
    lesson = g.get(f"/v1/lessons/{item.lesson_id}?offline=1").json()
    key = next(i for i in lesson["items"] if i["id"] == item.id)["answer_key"]
    assert key == {"accepted": [expected], "strict": True}
    # The verdict logged is the server's.
    db.expire_all()
    verdicts = db.scalars(
        select(Attempt.verdict).where(Attempt.item_id == item.id).order_by(Attempt.id)
    ).all()
    assert [v.value for v in verdicts][-3:] == ["almost", "incorrect", "correct"]


@db_only
def test_player_prefs_and_native_only(
    engine: Engine, store: InMemoryObjectStore, db: Session
) -> None:
    item = db.get(Item, "sw.u01.l01.i01")
    assert item is not None and item.type is ExerciseType.choose_meaning
    db.execute(delete(AudioAsset).where(AudioAsset.item_id == item.id))
    db.add(
        AudioAsset(
            item_id=item.id,
            source=AudioSource.synthetic,
            listen_status="approved",
            storage_key="audio/sw/x/synthetic.opus",
            sha256="0" * 64,
        )
    )
    refresh_audio_status(db, [item])
    db.commit()

    anon = make_client(engine, store, pending=False)
    assert "prefs" not in anon.get("/v1/lessons/sw.u01.l01").json()

    g = guest_client(engine, store)
    lesson = g.get("/v1/lessons/sw.u01.l01").json()
    assert lesson["prefs"] == {"playback_rate": 1.0, "show_translations": True}
    dto = next(i for i in lesson["items"] if i["id"] == item.id)
    assert (dto["audio_source"], dto["audio_status"]) == ("synthetic", "ready")

    g.patch(
        "/v1/me/settings",
        json={"native_audio_only": True, "playback_rate": 0.75, "show_translations": False},
    )
    lesson = g.get("/v1/lessons/sw.u01.l01").json()
    assert lesson["prefs"] == {"playback_rate": 0.75, "show_translations": False}
    dto = next(i for i in lesson["items"] if i["id"] == item.id)
    assert "audio_url" not in dto and dto["audio_status"] == "missing"


@db_only
def test_guest_settings_merge_into_the_account(
    engine: Engine, store: InMemoryObjectStore, db: Session
) -> None:
    g = guest_client(engine, store)
    g.patch("/v1/me/settings", json={"strict_tildes": True, "playback_rate": 0.75})
    gid = uuid.UUID(g.get("/v1/me").json()["id"])
    user = User(email="merge@example.com", settings={"playback_rate": 1.25})
    db.add(user)
    db.flush()
    assert merge_guest(db, gid, user.id)
    db.commit()
    db.refresh(user)
    assert user.settings == {"strict_tildes": True, "playback_rate": 1.25}


# ───────────── Download my data ─────────────


@db_only
def test_export_has_own_rows_only(engine: Engine, store: InMemoryObjectStore, db: Session) -> None:
    a = as_user(engine, db, store, "a@example.com", "sw")
    b = as_user(engine, db, store, "b@example.com")
    for c in (a, b):
        enrol(c, "sw")
        run = play(c, db, "sw.u01.l01")
        assert complete(c, "sw.u01.l01", run.token).status_code == 200
    a.patch("/v1/me/settings", json={"strict_tildes": True})
    a_id, b_id = user_id(db, "a@example.com"), user_id(db, "b@example.com")
    task = task_for(db, PENDING_AUDIO)
    skip = a.post(f"/v1/reviewer/tasks/{task}/decision", json={"decision": "skip"})
    assert skip.status_code == 200, skip.text

    res = a.get("/v1/me/export")
    assert res.status_code == 200, res.text
    assert res.headers["content-disposition"].startswith('attachment; filename="tamka-data-')
    data = res.json()
    assert data["format"] == "tamka-export-v1"
    assert data["account"]["email"] == "a@example.com"
    assert data["settings"]["strict_tildes"] is True
    mine = db.scalar(select(func.count()).select_from(Attempt).where(Attempt.user_id == a_id))
    assert len(data["attempts"]) == mine and mine
    assert data["cards"] and data["lesson_completions"] and data["enrolments"]
    assert [d["task_id"] for d in data["review_decisions"]] == [task]
    assert data["roles"] == ["reviewer"]
    assert [(e["event"], e["role"], e["lang"], e["about_you"]) for e in data["role_events"]] == [
        ("granted", "reviewer", "sw", True)
    ]
    raw = json.dumps(data)
    assert "b@example.com" not in raw and str(b_id) not in raw

    # A guest can download theirs too (no reviewer sections).
    g = guest_client(engine, store)
    gdata = g.get("/v1/me/export").json()
    assert gdata["account"]["kind"] == "guest" and "review_decisions" not in gdata

    for _ in range(4):
        assert a.get("/v1/me/export").status_code == 200
    limited = a.get("/v1/me/export")
    assert limited.status_code == 429 and limited.json()["error"]["code"] == "rate_limited"


# ───────────── Delete account: scheduled, restorable for 30 days, then final ─────────────

T0 = datetime(2026, 11, 24, 10, 0, tzinfo=UTC)


class Clock:
    """Freezes `tamka.account.deletion.utcnow` (the deletion clock)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, at: datetime) -> None:
        self.now = at
        monkeypatch.setattr(deletion, "utcnow", lambda: self.now)

    def set(self, at: datetime) -> None:
        self.now = at


def app_client(engine: Engine, store: InMemoryObjectStore, **settings: Any) -> TestClient:
    """`make_client` with chosen settings (an email outbox, the final action)."""
    app = create_app()

    def session() -> Iterator[Session]:
        with Session(engine, expire_on_commit=False) as s:
            yield s

    conf = Settings(session_secret=SECRET, fsrs_fuzzing=False, **settings)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_settings] = lambda: conf
    app.dependency_overrides[get_object_store] = lambda: store
    return TestClient(app)


def as_user_with(c: TestClient, uid: uuid.UUID) -> TestClient:
    c.cookies.set("tamka_session", session_cookie("user", uid))
    c.cookies.set("tamka_csrf", "csrf-token")
    c.headers["X-CSRF-Token"] = "csrf-token"
    return c


def sign_in(c: TestClient, db: Session, email: str) -> Any:
    """Open a fresh magic link for `email` in this browser."""
    token = create_magic_link(db, email, ttl=timedelta(minutes=15))
    db.commit()
    return c.post("/v1/auth/verify", json={"token": token})


def recorded(
    engine: Engine, db: Session, store: InMemoryObjectStore, email: str, **kw: Any
) -> tuple[TestClient, uuid.UUID, str]:
    """A Kiswahili reviewer with progress, settings and a native recording of VERIFIED_ITEM
    under a credited voice consent. Returns their client, id and the recording's storage key."""
    c = as_user(engine, db, store, email, "sw", **kw)
    uid = user_id(db, email)
    enrol(c, "sw")
    run = play(c, db, "sw.u01.l01")
    assert complete(c, "sw.u01.l01", run.token).status_code == 200
    c.patch("/v1/me/settings", json={"theme": "dark"})
    consent = {**CONSENT, "credit": True, "credit_name": "Wanjiru"}
    assert c.post("/v1/reviewer/voice-consent", json=consent).status_code == 201
    up = upload(c, task_for(db, VERIFIED_ITEM), WEBM)
    assert up.status_code == 201, up.text
    db.expire_all()
    key = db.scalar(select(AudioAsset.storage_key).where(AudioAsset.recorded_by == uid))
    assert key is not None and store.get(key) is not None
    return c, uid, key


def heard(engine: Engine, store: InMemoryObjectStore) -> str | None:
    """What another learner hears for VERIFIED_ITEM: "native", "synthetic" or None."""
    source: str | None = lesson_item(make_client(engine, store, pending=False), VERIFIED_ITEM).get(
        "audio_source"
    )
    return source


def ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


def deletion_events(db: Session) -> list[tuple[str, str | None]]:
    db.expire_all()
    return [
        (r.event, r.final_action)
        for r in db.scalars(select(AccountDeletion).order_by(AccountDeletion.id))
    ]


@db_only
def test_delete_schedules_and_deactivates_now(
    engine: Engine,
    store: InMemoryObjectStore,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    Clock(monkeypatch, T0)
    email = "leaving@example.com"
    c, uid, key = recorded(engine, db, store, email)
    assert heard(engine, store) == "native"
    merged_guest = Guest(merged_into=uid)
    db.add(merged_guest)
    db.commit()
    elsewhere = make_client(engine, store, pending=False)  # another device of the same account
    elsewhere.cookies.set("tamka_session", session_cookie("user", uid))
    old_guest = make_client(engine, store, pending=False)
    old_guest.cookies.set("tamka_session", session_cookie("guest", merged_guest.id))
    # S-01: a merged guest's cookie is no sign-in, before the deletion as after it.
    assert old_guest.get("/v1/me").status_code == 401
    attempts = db.scalar(select(func.count()).select_from(Attempt).where(Attempt.user_id == uid))

    # Guarded: guests can't, and the confirmation must be typed.
    g = guest_client(engine, store)
    assert g.post("/v1/me/delete", json={"confirm": "delete"}).json()["error"]["code"] == (
        "account_required"
    )
    bad = c.post("/v1/me/delete", json={"confirm": "yes"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "confirmation_required"
    assert c.get("/v1/me").json()["deletion_policy"] == {"grace_days": 30, "final_action": "retain"}

    outbox = tmp_path / "outbox"
    mailer = as_user_with(app_client(engine, store, email_outbox_dir=str(outbox)), uid)
    res = mailer.post("/v1/me/delete", json={"confirm": "Delete"})
    assert res.status_code == 200, res.text
    due = T0 + timedelta(days=30)
    body = res.json()["deletion"]
    assert (ts(body["due_at"]), body["final_action"]) == (due, "retain")
    assert "tamka_session" in res.headers.get("set-cookie", "")

    # Signed out everywhere, at once.
    for client in (c, elsewhere, old_guest):
        assert client.get("/v1/me").status_code == 401
    # Nothing moved or erased: the row, the email, the progress and the recording all stay.
    db.expire_all()
    user = db.get(User, uid)
    assert user is not None and user.email == email and user.deleted_at is None
    assert (user.deletion_requested_at, user.deletion_due_at) == (T0, due)
    assert user.settings == {"theme": "dark"}
    assert db.scalar(select(func.count()).select_from(Attempt).where(Attempt.user_id == uid)) == (
        attempts
    )
    assert db.scalar(select(func.count()).select_from(UserRoleGrant).where(
        UserRoleGrant.user_id == uid
    )) == 1  # fmt: skip
    assert store.get(key) is not None
    # ...but a deactivated account's recording is never served.
    assert heard(engine, store) != "native"
    assert deletion_events(db) == [("scheduled", None)]
    record = db.scalar(select(AccountDeletion))
    assert record is not None and record.subject_sha256 == subject_hash(uid)
    assert record.due_at == due
    # The confirmation email: the date and how to restore, no tracking.
    sent = [json.loads(p.read_text()) for p in sorted(outbox.glob("*.json"))]
    assert [m["subject"] for m in sent] == [
        "Your Tamka account will be deleted on 24 December 2026"
    ]
    assert sent[0]["to"] == email and "/save?intent=login" in sent[0]["text"]
    assert "Restore" in sent[0]["text"]

    # Scheduling twice changes nothing (and sends nothing).
    again = deletion.schedule_deletion(db, uid)
    db.commit()
    assert again.already and again.due_at == due and deletion_events(db) == [("scheduled", None)]


@db_only
def test_sign_in_offers_restore_and_restore_brings_everything_back(
    engine: Engine,
    store: InMemoryObjectStore,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    Clock(monkeypatch, T0)
    email = "back@example.com"
    c, uid, key = recorded(engine, db, store, email)
    assert c.post("/v1/me/delete", json={"confirm": "delete"}).status_code == 200

    # A browser with a guest session signs in with a magic link: no session, a restore offer.
    browser = guest_client(engine, store)
    guest_id = uuid.UUID(browser.get("/v1/me").json()["id"])
    res = sign_in(browser, db, email)
    assert res.status_code == 200, res.text
    assert res.json()["user"] == {"id": str(uid), "email": email}
    assert ts(res.json()["scheduled_deletion"]["due_at"]) == T0 + timedelta(days=30)
    assert "tamka_restore" in browser.cookies
    assert browser.get("/v1/me").json()["kind"] == "guest"  # still the guest, not the account

    # Restoring needs the CSRF header, and the restore cookie.
    browser.headers["X-CSRF-Token"] = browser.cookies["tamka_csrf"]
    stranger = guest_client(engine, store)
    res = stranger.post("/v1/me/restore")
    assert (res.status_code, res.json()["error"]["code"]) == (401, "restore_expired")
    del browser.headers["X-CSRF-Token"]
    assert browser.post("/v1/me/restore").status_code == 403
    browser.headers["X-CSRF-Token"] = browser.cookies["tamka_csrf"]
    res = browser.post("/v1/me/restore")
    assert res.status_code == 200, res.text
    assert res.json()["user"] == {"id": str(uid), "email": email}
    browser.headers["X-CSRF-Token"] = browser.cookies["tamka_csrf"]
    me = browser.get("/v1/me").json()
    assert (me["kind"], me["id"], me["email"]) == ("user", str(uid), email)
    assert me["settings"] == {"theme": "dark"} and [e["lang"] for e in me["enrolments"]] == ["sw"]
    assert "reviewer" in me["roles"]
    db.expire_all()
    user = db.get(User, uid)
    assert user is not None and user.deletion_requested_at is None and user.deletion_due_at is None
    guest = db.get(Guest, guest_id)
    assert guest is not None and guest.merged_into == uid  # merged, as a sign-in would
    assert heard(engine, store) == "native" and store.get(key) is not None
    assert deletion_events(db) == [("scheduled", None), ("restored", None)]

    # "Keep it scheduled": the restore cookie is forgotten and nothing changes.
    assert browser.post("/v1/me/delete", json={"confirm": "delete"}).status_code == 200
    other = make_client(engine, store, pending=False)
    assert sign_in(other, db, email).json()["scheduled_deletion"]
    other.headers["X-CSRF-Token"] = other.cookies["tamka_csrf"]
    assert other.delete("/v1/me/restore").status_code == 204
    res = other.post("/v1/me/restore")
    assert (res.status_code, res.json()["error"]["code"]) == (401, "restore_expired")
    db.expire_all()
    user = db.get(User, uid)
    assert user is not None and user.deletion_due_at is not None


@db_only
def test_finalise_after_30_days_retain_keeps_everything(
    engine: Engine,
    store: InMemoryObjectStore,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch, T0)
    email = "retained@example.com"
    c, uid, key = recorded(engine, db, store, email, lead=True)
    db.add(Report(item_id="sw.u01.l01.i01", user_id=uid, reason="wrong_translation", details="x"))
    db.commit()
    assert c.post("/v1/me/delete", json={"confirm": "delete"}).status_code == 200

    # Not before the 30 days are over (the daily job runs every night).
    clock.set(T0 + timedelta(days=29, hours=23))
    assert finalise_deletions(db, store) == ["0 account deletion(s) finalised (retain)"]
    clock.set(T0 + timedelta(days=30, minutes=1))
    assert finalise_deletions(db, store, dry_run=True) == [
        f"would finalise {subject_hash(uid)} (retain, 0 recording(s) deleted)",
        "1 account deletion(s) would finalise (retain)",
    ]
    lines = finalise_deletions(db, store)
    assert lines[-1] == "1 account deletion(s) finalised (retain)"
    assert finalise_deletions(db, store)[-1] == "0 account deletion(s) finalised (retain)"

    db.expire_all()
    user = db.get(User, uid)
    assert user is not None and user.deleted_at == T0 + timedelta(days=30, minutes=1)
    assert user.email == email and user.settings == {"theme": "dark"}  # kept: retain
    assert db.scalar(select(func.count()).select_from(Attempt).where(Attempt.user_id == uid))
    assert db.scalar(select(Report.details).where(Report.user_id == uid)) == "x"
    assert store.get(key) is not None and heard(engine, store) != "native"  # kept, never served
    consent = db.scalar(select(VoiceConsent).where(VoiceConsent.user_id == uid))
    assert consent is not None and consent.withdrawn_at is None
    # Roles end; the audit log says so.
    assert db.scalar(select(UserRoleGrant).where(UserRoleGrant.user_id == uid)) is None
    revoked = db.scalars(select(RoleEvent).where(RoleEvent.event == "revoked")).all()
    assert [(e.role, e.lang, e.user_id, e.actor_id) for e in revoked] == [("lead", "sw", uid, uid)]
    assert deletion_events(db) == [("scheduled", None), ("finalised", "retain")]
    # It never signs in again, and can't be restored; the email can start a new account.
    assert c.get("/v1/me").status_code == 401
    browser = make_client(engine, store, pending=False)
    res = sign_in(browser, db, email)
    assert res.status_code == 200 and "scheduled_deletion" not in res.json()
    fresh = uuid.UUID(res.json()["user"]["id"])
    assert fresh != uid and browser.get("/v1/me").json()["enrolments"] == []
    assert restore_account_cmd(db, subject_hash(uid)) == (
        f"no account to restore for {subject_hash(uid)}"
    )
    # The kept recordings can still be withdrawn on request (the consent promises deletion).
    assert withdraw_voice_cmd(db, store, email) == (
        f"withdrew the voice consent of {email}: 1 recording(s) deleted"
    )
    assert store.get(key) is None
    db.expire_all()
    consent = db.scalar(select(VoiceConsent).where(VoiceConsent.user_id == uid))
    assert consent is not None and consent.withdrawn_at is not None


@db_only
def test_finalise_anonymise_removes_identifiers_and_recordings(
    engine: Engine,
    store: InMemoryObjectStore,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch, T0)
    email = "erased@example.com"
    c, uid, key = recorded(engine, db, store, email, lead=True)
    task = task_for(db, PENDING_AUDIO)
    decided = c.post(
        f"/v1/reviewer/tasks/{task}/decision",
        json={"decision": "approve", "dialect": "standard", "reasons": []},
    )
    assert decided.status_code == 200, decided.text
    db.add(Report(item_id="sw.u01.l01.i01", user_id=uid, reason="wrong_translation", details="x"))
    db.add(ReviewerInterest(email=email, lang="kln-nandi", proficiency="fluent"))
    db.add(MagicLink(token_hash="h" * 64, email=email, expires_at=func.now()))
    db.commit()
    decisions = db.scalar(
        select(func.count()).select_from(ReviewDecision).where(ReviewDecision.reviewer_id == uid)
    )
    assert c.post("/v1/me/delete", json={"confirm": "delete"}).status_code == 200

    clock.set(T0 + timedelta(days=31))
    assert finalise_deletions(db, store, action="anonymise")[0] == (
        f"finalised {subject_hash(uid)} (anonymise, 1 recording(s) deleted)"
    )
    db.expire_all()
    user = db.get(User, uid)
    assert user is not None and user.deleted_at is not None  # the row stays
    assert (user.email, user.display_name, user.settings) == (None, None, {})
    assert (
        db.scalar(select(func.count()).select_from(MagicLink).where(MagicLink.email == email)) == 0
    )
    assert db.scalar(select(ReviewerInterest).where(ReviewerInterest.email == email)) is None
    # Recordings deleted (consent-based: the consent promises it); the consent is withdrawn.
    assert store.get(key) is None
    assert db.scalar(select(AudioAsset).where(AudioAsset.recorded_by == uid)) is None
    consent = db.scalar(select(VoiceConsent).where(VoiceConsent.user_id == uid))
    assert consent is not None and consent.withdrawn_at and consent.credit_name is None
    # Learning data, review work, reports (with details) and logs stay on the same id.
    assert db.scalar(select(func.count()).select_from(Attempt).where(Attempt.user_id == uid))
    assert db.scalar(select(func.count()).select_from(Card).where(Card.user_id == uid))
    assert db.scalar(
        select(func.count()).select_from(ReviewDecision).where(ReviewDecision.reviewer_id == uid)
    ) == decisions  # fmt: skip
    assert db.scalar(select(Report.details).where(Report.user_id == uid)) == "x"
    signed = db.get(Item, PENDING_AUDIO)
    assert signed is not None and f"user:{uid}" in signed.reviewed_by
    kinds = set(db.scalars(select(VoiceEvent.kind).where(VoiceEvent.user_id == uid)))
    assert {
        "consent_given",
        "recording_uploaded",
        "recording_deleted",
        "consent_withdrawn",
    } <= kinds
    assert db.scalar(select(func.count()).select_from(Enrolment).where(Enrolment.user_id == uid))
    record = db.scalars(select(AccountDeletion).order_by(AccountDeletion.id)).all()[-1]
    assert (record.event, record.final_action, record.recordings_deleted) == (
        "finalised",
        "anonymise",
        1,
    )
    # The address is free for a new account.
    db.add(User(email=email))
    db.commit()
    assert user_id(db, email) != uid


@db_only
def test_append_only_guards_no_longer_move_rows(
    engine: Engine, store: InMemoryObjectStore, db: Session
) -> None:
    """Nothing moves a deleted account's rows any more (migration 0021): the `tamka.erasing`
    exception is gone, even towards an old tombstone."""
    c = as_user(engine, db, store, "guard@example.com", "sw")  # a `granted` role event
    play(c, db, "sw.u01.l01")
    uid = user_id(db, "guard@example.com")
    tomb = User(deleted_at=func.now())
    db.add(tomb)
    db.commit()
    p = {"u": uid, "t": tomb.id}
    for stmt in (
        "UPDATE attempts SET user_id = :t WHERE user_id = :u",
        "SET LOCAL tamka.erasing = 'on'; UPDATE attempts SET user_id = :t WHERE user_id = :u",
        "SET LOCAL tamka.erasing = 'on'; UPDATE role_events SET user_id = :t WHERE user_id = :u",
        "SET LOCAL tamka.erasing = 'on'; UPDATE role_events SET lang = 'ki' WHERE user_id = :u",
    ):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as conn:
            for part in stmt.split("; "):
                conn.execute(text(part), p)


# ───────────── the last admin, the CLI and re-applying after a restore ─────────────


@db_only
def test_the_last_active_admin_cant_schedule_a_deletion(
    engine: Engine, store: InMemoryObjectStore, db: Session
) -> None:
    owner = as_user(engine, db, store, "owner@example.com", admin=True)
    refused = owner.post("/v1/me/delete", json={"confirm": "delete"})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "last_admin"
    assert deletion_events(db) == []
    with pytest.raises(SystemExit, match="last admin"):
        delete_account_cmd(db, store, "owner@example.com", send_email=False)
    db.rollback()

    # With a second admin, the owner can go; then the second is the last *active* admin.
    second = as_user(engine, db, store, "second@example.com", admin=True)
    assert owner.post("/v1/me/delete", json={"confirm": "delete"}).status_code == 200
    refused = second.post("/v1/me/delete", json={"confirm": "delete"})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "last_admin"
    # The owner is restored (by the CLI, as for an emailed request); now the second can go.
    assert restore_account_cmd(db, "owner@example.com") == "restored owner@example.com"
    assert restore_account_cmd(db, "owner@example.com") == (
        "owner@example.com wasn't scheduled for deletion"
    )
    assert second.post("/v1/me/delete", json={"confirm": "delete"}).status_code == 200


@db_only
def test_cli_delete_now_and_reapply_after_a_restore(
    engine: Engine, store: InMemoryObjectStore, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(monkeypatch, T0)
    as_user(engine, db, store, "a@example.com")
    as_user(engine, db, store, "b@example.com")
    as_user(engine, db, store, "c@example.com")
    a, b, cc = (user_id(db, f"{x}@example.com") for x in "abc")

    out = delete_account_cmd(db, store, "a@example.com", send_email=False)
    assert (
        out
        == f"deletion of a@example.com scheduled: final on 2026-12-24, subject {subject_hash(a)}"
    )
    assert "already" in delete_account_cmd(db, store, "a@example.com", send_email=False)
    out = delete_account_cmd(db, store, "b@example.com", now=True, action="anonymise")
    assert out.startswith("deleted the account of b@example.com (anonymise)")
    db.expire_all()
    user_b = db.get(User, b)
    assert user_b is not None and user_b.deleted_at is not None and user_b.email is None
    assert delete_account_cmd(db, store, "b@example.com") == "no account for b@example.com"

    # After a backup restore: a scheduled line → the same due date; a finalised line → final now.
    out = reapply_deletion(db, store, subject_hash(cc), due=date(2026, 12, 20))
    assert out == f"scheduled again: final on 2026-12-20, subject {subject_hash(cc)}"
    db.expire_all()
    user_c = db.get(User, cc)
    assert user_c is not None and user_c.deletion_due_at == datetime(2026, 12, 20, 3, tzinfo=UTC)
    clock.set(datetime(2026, 12, 21, tzinfo=UTC))
    out = reapply_deletion(db, store, subject_hash(a), action="retain")
    assert out == f"deleted again (retain): subject {subject_hash(a)}"
    assert reapply_deletion(db, store, subject_hash(a)).startswith("no account matches")
    # A scheduled line whose date has passed is final at once.
    db.expire_all()
    user_c = db.get(User, cc)
    assert user_c is not None
    user_c.deletion_requested_at = user_c.deletion_due_at = None
    db.commit()
    out = reapply_deletion(db, store, subject_hash(cc), due=date(2026, 12, 1), action="retain")
    assert out.startswith("deleted again (retain)")


# ───────────── the admin console (A-01) and deletion ─────────────


@db_only
def test_the_admin_console_lists_and_restores_scheduled_deletions(
    engine: Engine, store: InMemoryObjectStore, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(monkeypatch, T0)
    clients = Clients(engine, db, store)
    admin = clients.user("owner@example.com", admin=True)
    leaving = clients.user("leaving@example.com", "sw")
    clients.user("staying@example.com", "sw")
    lid = user_id(db, "leaving@example.com")
    task = task_for(db, PENDING_AUDIO)
    decided = leaving.post(
        f"/v1/reviewer/tasks/{task}/decision",
        json={"decision": "approve", "dialect": "standard", "reasons": []},
    )
    assert decided.status_code == 200, decided.text
    assert leaving.post("/v1/me/delete", json={"confirm": "delete"}).status_code == 200

    page = admin.get("/v1/admin/deletions").json()
    assert page["final_action"] == "retain" and page["grace_days"] == 30
    [row] = page["scheduled"]
    assert (row["user_id"], row["email"], row["roles"]) == (
        str(lid),
        "leaving@example.com",
        ["reviewer"],
    )
    assert (ts(row["requested_at"]), ts(row["due_at"])) == (T0, T0 + timedelta(days=30))
    person = next(p for p in admin.get("/v1/admin/people").json()["people"] if p["id"] == str(lid))
    assert ts(person["deletion_due_at"]) == T0 + timedelta(days=30)
    learner = clients.user("learner@example.com")
    assert learner.get("/v1/admin/deletions").status_code == 403
    assert learner.post(f"/v1/admin/deletions/{lid}/restore").status_code == 403

    # Restore from the console: the person can sign in again.
    res = admin.post(f"/v1/admin/deletions/{lid}/restore")
    assert res.status_code == 200 and res.json() == {"restored": True}
    assert leaving.get("/v1/me").json()["email"] == "leaving@example.com"
    assert admin.get("/v1/admin/deletions").json()["scheduled"] == []

    # Finalised: gone from People and the console's lists; "Deleted account" in the logs.
    assert leaving.post("/v1/me/delete", json={"confirm": "delete"}).status_code == 200
    clock.set(T0 + timedelta(days=31))
    finalise_deletions(db, store)
    emails = [p["email"] for p in admin.get("/v1/admin/people").json()["people"]]
    assert emails == ["owner@example.com", "staying@example.com"]
    for params in ({"role": "reviewer"}, {"lang": "sw"}, {"q": "@"}, {"q": "leaving"}):
        listed = admin.get("/v1/admin/people", params=params).json()["people"]
        assert str(lid) not in {p["id"] for p in listed}, params
    gone = admin.post(f"/v1/admin/deletions/{lid}/restore")
    assert gone.status_code == 404 and gone.json()["error"]["code"] == "user_not_found"
    gone = admin.post("/v1/admin/roles/revoke", json={"user_id": str(lid), "role": "reviewer"})
    assert gone.status_code == 404 and gone.json()["error"]["code"] == "user_not_found"
    events = admin.get("/v1/admin/role-events").json()["events"]
    theirs = [e for e in events if e["user"] and e["user"]["id"] == str(lid)]
    assert {(e["event"], e["role"]) for e in theirs} == {
        ("granted", "reviewer"),
        ("revoked", "reviewer"),
    }
    assert all(e["user"] == {"id": str(lid), "email": None, "deleted": True} for e in theirs)
    quality = admin.get("/v1/admin/reviewers", params={"lang": "sw"}).json()["reviewers"]
    ghost = next(r for r in quality if r["user_id"] == str(lid))
    assert ghost["deleted"] is True and ghost["email"] is None and ghost["decisions"] == 1


# ───────────── "Native recordings only" everywhere (owner decision 5) ─────────────


@db_only
def test_native_only_applies_to_every_surface(
    engine: Engine, store: InMemoryObjectStore, db: Session
) -> None:
    """Word pages and the lexicon, the path's key phrases, the phrase of the day and the landing
    sample follow the learner's own setting; visitors and other learners keep the default."""
    plain = guest_client(engine, store)
    enrol(plain, "sw")
    phrase = plain.get("/v1/courses/sw/phrase-of-the-day").json()["phrase"]["id"]
    path = plain.get("/v1/courses/sw/path").json()
    key = path["units"][0]["lessons"][0]["key_phrase"]["id"]
    words = sorted({phrase, key})
    # Only approved synthetic clips: for those words, and for the sample's item.
    db.execute(delete(AudioAsset))
    for w in words:
        db.add(
            AudioAsset(
                lexeme_id=w, source=AudioSource.synthetic, listen_status="approved",
                storage_key=f"audio/sw/{w}/synthetic.opus", sha256="0" * 64,
            )
        )  # fmt: skip
    item = db.get(Item, VERIFIED_ITEM)
    assert item is not None
    db.add(
        AudioAsset(
            item_id=item.id, source=AudioSource.synthetic, listen_status="approved",
            storage_key="audio/sw/item/synthetic.opus", sha256="0" * 64,
        )
    )  # fmt: skip
    refresh_audio_status(db, list(db.scalars(select(Item))))
    db.commit()

    native = guest_client(engine, store)
    enrol(native, "sw")
    assert native.patch("/v1/me/settings", json={"native_audio_only": True}).status_code == 200
    visitor = make_client(engine, store, pending=False)

    def sources(c: TestClient) -> dict[str, str | None]:
        out: dict[str, str | None] = {}
        word = c.get(f"/v1/lexicon/{phrase}").json()["word"]
        out["word page"] = word.get("audio_source")
        listed = c.get("/v1/lexicon", params={"lang": "sw", "q": word["text"]}).json()["items"]
        out["lexicon"] = next(e for e in listed if e["id"] == phrase).get("audio_source")
        out["sample"] = c.get("/v1/demo/item").json()["item"].get("audio_source")
        if c is not visitor:
            p = c.get("/v1/courses/sw/path").json()
            out["key phrase"] = p["units"][0]["lessons"][0]["key_phrase"].get("audio_source")
            day = c.get("/v1/courses/sw/phrase-of-the-day").json()["phrase"]
            out["phrase of the day"] = day.get("audio_source")
            out["lesson"] = lesson_item(c, VERIFIED_ITEM).get("audio_source")
        return out

    assert set(sources(plain).values()) == {"synthetic"}
    assert set(sources(visitor).values()) == {"synthetic"}
    assert set(sources(native).values()) == {None}, sources(native)
