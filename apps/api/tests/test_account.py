"""M8-03: settings (and the server acting on them), Download my data, Delete my account.

docs/05-API.md → Settings, Your data; docs/09 → User rights. Strict tildes changes server-side
grading (CLAUDE.md rules 4 and 8); "Native recordings only" hides approved synthetic clips; the
export holds the learner's own rows only; deleting an account deletes the person and keeps
anonymised records under a tombstone, and the append-only guards allow exactly that.
"""

import json
import uuid
from collections.abc import Iterator
from typing import Any, Literal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, delete, func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tamka.account.api import export_limiter
from tamka.account.erase import subject_hash
from tamka.account.settings import LearnerSettings, merged, resolve
from tamka.auth.magic import merge_guest
from tamka.auth.session import Learner, encode_session
from tamka.core.settings import Settings
from tamka.grading import fold
from tamka.models import (
    AccountDeletion,
    Attempt,
    AudioAsset,
    AudioRating,
    AudioSource,
    Card,
    Enrolment,
    ExerciseType,
    Guest,
    Item,
    Lexeme,
    MagicLink,
    Report,
    ReviewDecision,
    ReviewerInterest,
    RoleEvent,
    User,
    VoiceConsent,
    VoiceEvent,
)
from tamka.storage import InMemoryObjectStore
from tamka.voice.clips import refresh_audio_status
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.test_lessons_api import SECRET, attempt, complete, lesson_item, make_client, play
from tests.test_voice import CONSENT, PENDING_AUDIO, WEBM, as_user, task_for, upload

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
def test_daily_goal_and_main_course(
    engine: Engine, store: InMemoryObjectStore, db: Session
) -> None:
    g = guest_client(engine, store)
    res = g.patch("/v1/me/settings", json={"daily_min": 15})
    assert res.json()["error"]["code"] == "no_enrolment"
    enrol(g, "sw", 5)
    enrol(g, "kln-nandi", 10)
    s = g.get("/v1/me/settings").json()["settings"]
    assert (s["main_lang"], s["daily_min"]) == ("kln-nandi", 10)  # the latest enrolment
    assert g.patch("/v1/me/settings", json={"main_lang": "ki"}).json()["error"]["code"] == (
        "language_not_enrolled"
    )
    s = g.patch("/v1/me/settings", json={"main_lang": "sw", "daily_min": 20}).json()["settings"]
    assert (s["main_lang"], s["daily_min"]) == ("sw", 20)
    # The goal is every course's; the path's ring reads it.
    gid = uuid.UUID(g.get("/v1/me").json()["id"])
    db.expire_all()
    mins = db.scalars(select(Enrolment.daily_min).where(Enrolment.guest_id == gid)).all()
    assert sorted(mins) == [20, 20]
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
    assert {e["event"] for e in data["role_events"]} == {"granted"}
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


# ───────────── Delete my account ─────────────


@db_only
def test_delete_account(engine: Engine, store: InMemoryObjectStore, db: Session) -> None:
    email = "leaving@example.com"
    c = as_user(engine, db, store, email, "sw", lead=True)
    uid = user_id(db, email)
    enrol(c, "sw")
    run = play(c, db, "sw.u01.l01")
    assert complete(c, "sw.u01.l01", run.token).status_code == 200
    c.patch("/v1/me/settings", json={"theme": "dark"})
    # A recording under a voice consent (credited by name).
    consent = {**CONSENT, "credit": True, "credit_name": "Wanjiru"}
    assert c.post("/v1/reviewer/voice-consent", json=consent).status_code == 201
    task = task_for(db, PENDING_AUDIO)
    up = upload(c, task, WEBM)
    assert up.status_code == 201, up.text
    db.expire_all()
    key = db.scalar(select(AudioAsset.storage_key).where(AudioAsset.recorded_by == uid))
    assert key is not None and store.get(key) is not None
    # Reviewer work: a lead's approval verifies the item (signed `user:<id>`).
    res = c.post(
        f"/v1/reviewer/tasks/{task}/decision",
        json={"decision": "approve", "dialect": "standard", "reasons": []},
    )
    assert res.status_code == 200, res.text
    # Rows elsewhere that name the person.
    db.add(
        AudioRating(
            asset_id=uuid.uuid4(), user_id=uid, lang="sw", item_id=PENDING_AUDIO, revision=1,
            text="x", verdict="sounds_right",
        )
    )  # fmt: skip
    db.add(Report(item_id="sw.u01.l01.i01", user_id=uid, reason="wrong_translation"))
    db.execute(update(Lexeme).where(Lexeme.id == "sw.asante").values(suggested_by=uid))
    db.add(ReviewerInterest(email=email, lang="kln-nandi", proficiency="fluent"))
    merged_guest = Guest(merged_into=uid)
    db.add(merged_guest)
    db.flush()
    db.add(
        MagicLink(
            token_hash="h" * 64, email=email, guest_id=merged_guest.id,
            expires_at=func.now(),
        )
    )  # fmt: skip
    db.commit()

    def count(model: Any, column: Any, who: uuid.UUID) -> int:
        return int(db.scalar(select(func.count()).select_from(model).where(column == who)) or 0)

    counts = {
        "attempts": count(Attempt, Attempt.user_id, uid),
        "cards": count(Card, Card.user_id, uid),
        "decisions": count(ReviewDecision, ReviewDecision.reviewer_id, uid),
    }
    assert all(counts.values()), counts
    elsewhere = make_client(engine, store, pending=False)  # another device of the same account
    elsewhere.cookies.set("tamka_session", session_cookie("user", uid))
    old_guest = make_client(engine, store, pending=False)
    old_guest.cookies.set("tamka_session", session_cookie("guest", merged_guest.id))
    assert old_guest.get("/v1/me").json()["kind"] == "user"

    # Guarded: guests can't, and the confirmation must be typed.
    g = guest_client(engine, store)
    assert g.post("/v1/me/delete", json={"confirm": "delete"}).json()["error"]["code"] == (
        "account_required"
    )
    bad = c.post("/v1/me/delete", json={"confirm": "yes"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "confirmation_required"

    res = c.post("/v1/me/delete", json={"confirm": "Delete"})
    assert res.status_code == 204, res.text
    assert "tamka_session" in res.headers.get("set-cookie", "")

    db.expire_all()
    # The person is gone, every session with them.
    assert db.get(User, uid) is None
    assert db.scalar(select(User).where(User.email == email)) is None
    assert elsewhere.get("/v1/me").status_code == 401
    assert old_guest.get("/v1/me").status_code == 401
    assert db.get(Guest, merged_guest.id) is None
    assert (
        db.scalar(select(func.count()).select_from(MagicLink).where(MagicLink.email == email)) == 0
    )
    assert db.scalar(select(ReviewerInterest).where(ReviewerInterest.email == email)) is None
    # Recordings: deleted from storage and the database; consents withdrawn, name cleared.
    assert store.get(key) is None
    assert db.scalar(select(AudioAsset).where(AudioAsset.storage_key == key)) is None

    # What's kept moved to one tombstone: anonymous, no email.
    tomb = db.scalar(select(User).where(User.deleted_at.is_not(None)))
    assert tomb is not None and tomb.email is None and tomb.settings == {}
    t = tomb.id
    assert count(Attempt, Attempt.user_id, t) == counts["attempts"]
    assert count(Card, Card.user_id, t) == counts["cards"]
    assert count(ReviewDecision, ReviewDecision.reviewer_id, t) == counts["decisions"]
    assert count(Attempt, Attempt.user_id, uid) == 0
    assert count(Enrolment, Enrolment.user_id, t) == 0
    signed = db.get(Item, PENDING_AUDIO)
    assert signed is not None and f"user:{t}" in signed.reviewed_by
    assert f"user:{uid}" not in json.dumps(db.scalars(select(Item.reviewed_by)).all())
    consents = db.scalars(select(VoiceConsent).where(VoiceConsent.user_id == t)).all()
    assert consents and all(c.withdrawn_at and c.credit_name is None for c in consents)
    kinds = db.scalars(select(VoiceEvent.kind).where(VoiceEvent.user_id == t)).all()
    assert {"consent_given", "recording_uploaded", "recording_deleted", "consent_withdrawn"} <= set(
        kinds
    )
    assert db.scalar(select(AudioRating.user_id)) == t
    assert db.scalar(select(Report.user_id).where(Report.reason == "wrong_translation")) == t
    lexeme = db.get(Lexeme, "sw.asante")
    assert lexeme is not None and lexeme.suggested_by == t
    assert set(db.scalars(select(RoleEvent.user_id))) == {t}
    # A non-personal record of the deletion.
    record = db.scalar(select(AccountDeletion))
    assert record is not None and record.subject_sha256 == subject_hash(uid)
    assert record.recordings_deleted == 1

    # The email can sign up again: a fresh account.
    db.add(User(email=email))
    db.commit()
    assert user_id(db, email) != uid


@db_only
def test_append_only_guards_allow_only_the_move_to_a_tombstone(
    engine: Engine, store: InMemoryObjectStore, db: Session
) -> None:
    c = as_user(engine, db, store, "guard@example.com", "sw")  # a `granted` role event
    play(c, db, "sw.u01.l01")
    uid = user_id(db, "guard@example.com")
    live = User(email="other@example.com")
    tomb = User(deleted_at=func.now())
    db.add_all([live, tomb])
    db.commit()
    p = {"u": uid, "live": live.id, "t": tomb.id}
    for stmt in (
        # No flag: append-only as ever.
        "UPDATE attempts SET user_id = :t WHERE user_id = :u",
        "UPDATE role_events SET user_id = :t WHERE user_id = :u",
        # The flag, but to a live account.
        "SET LOCAL tamka.erasing = 'on'; UPDATE attempts SET user_id = :live WHERE user_id = :u",
        # The flag, but changing something else too.
        "SET LOCAL tamka.erasing = 'on'; "
        "UPDATE attempts SET user_id = :t, verdict = 'correct' WHERE user_id = :u",
        "SET LOCAL tamka.erasing = 'on'; DELETE FROM attempts WHERE user_id = :u",
        "SET LOCAL tamka.erasing = 'on'; UPDATE role_events SET lang = 'ki' WHERE user_id = :u",
        "SET LOCAL tamka.erasing = 'on'; UPDATE role_events SET user_id = NULL WHERE user_id = :u",
    ):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as conn:
            for part in stmt.split("; "):
                conn.execute(text(part), p)
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL tamka.erasing = 'on'"))
        moved = conn.execute(text("UPDATE attempts SET user_id = :t WHERE user_id = :u"), p)
        assert moved.rowcount > 0
