"""R-13 (owner decision 14): blind A/B listening tests on /admin/listening with invite links.

Bundles are built here: sine-tone WAVs and placeholder texts ("Pair one", no Kenyan-language
content), as `python -m tamka_voices.eval_voice --bundle` writes them.
"""

from __future__ import annotations

import io
import json
import logging
import math
import struct
import uuid
import wave
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select, update
from sqlalchemy.orm import Session

from tamka.core.errors import ApiError
from tamka.listening import service
from tamka.listening.api import listen_limiter
from tamka.models import ListeningAnswer, ListeningInvite
from tamka.storage import InMemoryObjectStore
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.test_lessons_api import make_client
from tests.test_voice import as_user

BASE = "/v1/admin/listening"


def tone(freq: float, seconds: float = 0.5, rate: int = 24_000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(
            b"".join(
                struct.pack("<h", round(6000 * math.sin(2 * math.pi * freq * i / rate)))
                for i in range(int(seconds * rate))
            )
        )
    return buf.getvalue()


def bundle(pairs: int = 2, **manifest: Any) -> bytes:
    """`pairs` pairs: clip c<2n> real, c<2n+1> synthetic; real is A for even pairs."""
    buf = io.BytesIO()
    body: dict[str, Any] = {
        "format": service.FORMAT,
        "lang": "kln-nandi",
        "title": "Test voice v1",
        "created_at": "2026-11-29T00:00:00+00:00",
        "pairs": [],
    }
    with zipfile.ZipFile(buf, "w") as zf:
        for n in range(pairs):
            real, synth = f"clips/c{2 * n}.wav", f"clips/c{2 * n + 1}.wav"
            zf.writestr(real, tone(200 + 10 * n))
            zf.writestr(synth, tone(400 + 10 * n))
            first = n % 2 == 0
            body["pairs"].append(
                {
                    "pair_id": f"p{n}",
                    "text": f"Pair {n}",
                    "system": "finetuned" if n % 2 == 0 else "stock",
                    "a": real if first else synth,
                    "b": synth if first else real,
                    "real": "A" if first else "B",
                }
            )
        body |= manifest
        zf.writestr("manifest.json", json.dumps(body))
    return buf.getvalue()


# ───────────── pure checks ─────────────


def test_wilson_interval() -> None:
    assert service.wilson(0, 0) is None
    low, high = service.wilson(5, 10) or (0, 0)
    assert (round(low, 3), round(high, 3)) == (0.237, 0.763)
    low, high = service.wilson(10, 10) or (0, 0)
    assert high == pytest.approx(1.0) and 0.69 < low < 0.73


def test_the_bundle_is_checked() -> None:
    def refused(data: bytes) -> str:
        with pytest.raises(ApiError) as err:
            service.read_bundle(data)
        return err.value.message

    assert "isn't a zip" in refused(b"nope")
    assert "tamka-listening/1" in refused(bundle(format="other"))
    assert "1 to 300 pairs" in refused(bundle(pairs=0))
    bad = json.loads(zipfile.ZipFile(io.BytesIO(bundle())).read("manifest.json"))
    bad["pairs"][0]["real"] = "C"
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(bundle())) as src, zipfile.ZipFile(buf, "w") as dst:
        for name in src.namelist():
            dst.writestr(name, json.dumps(bad) if name == "manifest.json" else src.read(name))
    assert "real must be A or B" in refused(buf.getvalue())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", zipfile.ZipFile(io.BytesIO(bundle())).read("manifest.json"))
    assert "isn't in the zip" in refused(buf.getvalue())
    ok = service.read_bundle(bundle())
    assert (ok.lang, ok.title, len(ok.pairs), len(ok.clips)) == ("kln-nandi", "Test voice v1", 2, 4)


# ───────────── database ─────────────

db_only = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_listen_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_listen", template=template) as url:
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
    listen_limiter.reset()


def upload(c: TestClient, data: bytes) -> Any:
    return c.post(BASE, content=data, headers={"Content-Type": "application/zip"})


def token_of(url: str) -> str:
    return url.rsplit("/listen/", 1)[1]


@db_only
def test_only_admins_manage_tests_and_listeners_need_no_account(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    lead = as_user(engine, db, store, "lead@example.com", "kln-nandi", lead=True)
    assert upload(lead, bundle()).json()["error"]["code"] == "forbidden_role"
    assert lead.get(BASE).json()["error"]["code"] == "forbidden_role"
    anonymous = make_client(engine, store, pending=False)
    assert anonymous.get(BASE).status_code == 401

    admin = as_user(engine, db, store, "owner@example.com", admin=True)
    data = bundle()  # once: zip entries carry a timestamp, so each build hashes differently
    admin.headers.pop("X-CSRF-Token")
    assert upload(admin, data).json()["error"]["code"] == "csrf_failed"
    admin.headers["X-CSRF-Token"] = "csrf-token"
    res = upload(admin, data)
    assert res.status_code == 200, res.text
    test = res.json()
    assert (test["title"], test["pairs"], test["status"], test["listeners"]) == (
        "Test voice v1",
        2,
        "open",
        0,
    )
    assert len(store.objects) == 4
    assert all(k.startswith(f"listening/{test['id']}/") for k in store.objects)
    assert upload(admin, data).json()["error"]["code"] == "bundle_exists"
    assert upload(admin, bundle(lang="xx")).json()["error"]["code"] == "invalid_bundle"
    page = admin.get(BASE).json()
    assert [t["id"] for t in page["tests"]] == [test["id"]] and page["max_invites"] == 10

    # Invites: up to 10 at a time; the links carry the token, the database only its hash.
    assert admin.post(f"{BASE}/{test['id']}/invites", json={"count": 11}).status_code == 400
    made = admin.post(f"{BASE}/{test['id']}/invites", json={"count": 5}).json()["invites"]
    assert [i["label"] for i in made] == [f"Listener {n}" for n in range(1, 6)]
    token = token_of(made[0]["url"])
    db.expire_all()
    hashes = set(db.scalars(select(ListeningInvite.token_sha256)))
    assert service.token_hash(token) in hashes and token not in hashes

    # The listener: no session, no CSRF header; the page never says which clip is real.
    listener = make_client(engine, store, pending=False)
    view = listener.get(f"/v1/listen/{token}")
    assert view.status_code == 200, view.text
    body = view.json()
    assert (body["total"], body["answered"]) == (2, 0)
    flat = json.dumps(body)
    for secret in ('"real"', "finetuned", "stock", "pair_key", "system"):
        assert secret not in flat
    assert body["pairs"][0]["a_url"].startswith("memory://")
    assert "expires_in=900" in body["pairs"][0]["a_url"]

    pair = body["pairs"][0]["id"]
    ans = listener.post(f"/v1/listen/{token}/answers", json={"pair_id": pair, "picked": "A"})
    assert ans.json() == {"answered": 1, "total": 2}
    again = listener.post(f"/v1/listen/{token}/answers", json={"pair_id": pair, "picked": "B"})
    assert again.json() == {"answered": 1, "total": 2}  # replaced, not added
    db.expire_all()
    assert [a.picked for a in db.scalars(select(ListeningAnswer))] == ["B"]
    assert listener.get(f"/v1/listen/{token}").json()["answered"] == 1
    bad = listener.post(f"/v1/listen/{token}/answers", json={"pair_id": pair, "picked": "C"})
    assert bad.status_code == 400

    # Unknown, revoked and expired links all get the same 404.
    def gone(t: str) -> tuple[int, str]:
        r = listener.get(f"/v1/listen/{t}")
        return r.status_code, r.json()["error"]["code"]

    assert gone("x" * 43) == (404, "invite_not_found")
    assert gone("short") == (404, "invite_not_found")
    revoked = admin.post(f"{BASE}/{test['id']}/invites/{made[1]['id']}/revoke").json()
    assert revoked["status"] == "revoked"
    assert gone(token_of(made[1]["url"])) == (404, "invite_not_found")
    db.execute(
        update(ListeningInvite)
        .where(ListeningInvite.id == uuid.UUID(made[2]["id"]))
        .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    db.commit()
    assert gone(token_of(made[2]["url"])) == (404, "invite_not_found")
    post = listener.post(
        f"/v1/listen/{token_of(made[2]['url'])}/answers", json={"pair_id": pair, "picked": "A"}
    )
    assert post.status_code == 404

    # Closing the test stops every link and new invites; the results stay.
    closed = admin.post(f"{BASE}/{test['id']}/close").json()
    assert closed["status"] == "closed"
    assert gone(token) == (404, "invite_not_found")
    more = admin.post(f"{BASE}/{test['id']}/invites", json={"count": 1})
    assert more.json()["error"]["code"] == "test_closed"
    detail = admin.get(f"{BASE}/{test['id']}").json()
    assert detail["results"]["listeners"] == 1
    assert {i["status"] for i in detail["invites"]} == {"revoked", "closed"}


@db_only
def test_results_count_listeners_with_a_confidence_interval(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    admin = as_user(engine, db, store, "owner@example.com", admin=True)
    test = upload(admin, bundle()).json()
    made = admin.post(f"{BASE}/{test['id']}/invites", json={"count": 5}).json()["invites"]
    listener = make_client(engine, store, pending=False)
    # Pair p0 (finetuned): real is A. Pair p1 (stock): real is B.
    picks = {"p0": ["A", "A", "A", "B", "unsure"], "p1": ["B", "B", "B", "B", "B"]}
    for n, invite in enumerate(made):
        token = token_of(invite["url"])
        view = listener.get(f"/v1/listen/{token}").json()
        texts = {p["text"]: p["id"] for p in view["pairs"]}
        for key, choices in picks.items():
            pair_id = texts[f"Pair {key[1]}"]
            listener.post(
                f"/v1/listen/{token}/answers", json={"pair_id": pair_id, "picked": choices[n]}
            )
    detail = admin.get(f"{BASE}/{test['id']}").json()
    res = detail["results"]
    assert res["listeners"] == 5
    p0, p1 = res["pairs"]
    assert (p0["n"], p0["spotted"], p0["fooled"], p0["unsure"], p0["spotted_rate"]) == (
        5,
        3,
        1,
        1,
        0.75,
    )
    assert p0["ci_low"] < 0.75 < p0["ci_high"]
    assert (p1["n"], p1["spotted"], p1["spotted_rate"], p1["ci_high"]) == (5, 5, 1.0, 1.0)
    systems = {s["system"]: s for s in res["systems"]}
    assert systems["finetuned"]["pairs"] == 1 and systems["finetuned"]["n"] == 5
    assert all(i["answered"] == 2 and i["first_seen_at"] for i in detail["invites"])
    assert detail["test"]["listeners"] == 5 and detail["test"]["active_invites"] == 5
    # Each listener has their own order (seeded by the invite), stable across loads.
    token = token_of(made[0]["url"])
    first = [p["id"] for p in listener.get(f"/v1/listen/{token}").json()["pairs"]]
    assert first == [p["id"] for p in listener.get(f"/v1/listen/{token}").json()["pairs"]]

    # Deleting the test (a speaker withdrew) removes the answers, the links and the clips.
    assert admin.delete(f"{BASE}/{test['id']}").json() == {"deleted_clips": 4}
    assert store.objects == {}
    assert admin.get(f"{BASE}/{test['id']}").json()["error"]["code"] == "test_not_found"
    assert listener.get(f"/v1/listen/{token}").status_code == 404
    db.expire_all()
    assert db.scalars(select(ListeningAnswer)).all() == []


@db_only
def test_listener_requests_are_rate_limited(
    engine: Engine, db: Session, store: InMemoryObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(listen_limiter, "limit", 2)
    listener = make_client(engine, store, pending=False)
    assert listener.get(f"/v1/listen/{'x' * 43}").status_code == 404
    assert listener.get(f"/v1/listen/{'x' * 43}").status_code == 404
    res = listener.get(f"/v1/listen/{'x' * 43}")
    assert (res.status_code, res.json()["error"]["code"]) == (429, "rate_limited")


@db_only
def test_the_access_log_never_carries_a_listener_token(
    engine: Engine, store: InMemoryObjectStore, caplog: pytest.LogCaptureFixture
) -> None:
    access = logging.getLogger("tamka.access")
    access.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger="tamka.access")
    token = "y" * 43
    try:
        make_client(engine, store, pending=False).get(f"/v1/listen/{token}")
    finally:
        access.removeHandler(caplog.handler)
    paths = [getattr(r, "path", None) for r in caplog.records if r.name == "tamka.access"]
    assert paths and set(paths) == {"/v1/listen/{token}"}  # caplog may see a record twice
    # (httpx, the test client, logs its own request URL; only the app's loggers matter)
    assert not any(token in r.getMessage() for r in caplog.records if r.name.startswith("tamka"))
    assert not any(token in str(vars(r)) for r in caplog.records if r.name.startswith("tamka"))
