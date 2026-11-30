"""S-01 security audit (docs/security/2026-11-24-audit.md): the route inventory and its role
matrix, CSRF on every state-changing route, body caps, rate limits, log redaction, and the
timeouts on outbound calls.

The first half needs no database: the session check runs before any query, so these tests run
everywhere. The second half (marked) uses a loaded copy of the fixture content.
"""

from __future__ import annotations

import json
import logging
import sys
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool

from tamka.admin.__main__ import grant
from tamka.auth.email import EmailError, ResendSender, magic_link_email
from tamka.auth.roles import require_admin, require_reviewer
from tamka.auth.session import (
    Learner,
    encode_session,
    optional_learner,
    require_csrf,
    require_learner,
)
from tamka.core import db as core_db
from tamka.core.bodylimit import JSON_BODY_MAX, STUDIO_IMPORT_MAX, UPLOAD_BODY_MAX
from tamka.core.db import get_session
from tamka.core.logging import REDACTED_EMAIL, JsonFormatter
from tamka.core.ratelimit import RateLimiter
from tamka.core.settings import Settings, get_settings
from tamka.main import create_app
from tamka.models import Item, ReviewerInterest, ReviewTask, User
from tamka.storage import InMemoryObjectStore, get_object_store
from tamka.storage.s3 import client_config
from tamka.voice.transcode import get_transcoder
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.fakes import fake_transcode
from tests.test_lessons_api import SECRET

# ───────────── the route inventory ─────────────

# Routes anyone may call without a session. Everything else needs one (401 auth_required).
PUBLIC: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/health"),
        ("GET", "/health/ready"),
        ("POST", "/v1/session/guest"),  # how a client gets a session
        ("POST", "/v1/auth/verify"),  # the one-time token is the credential
        ("POST", "/v1/auth/logout"),  # CSRF only: signing out needs no live session
        # M8-05: which sign-in methods are on (the web hides phone sign-in when it's off). The
        # phone routes themselves need a session and CSRF: a code works only in the session that
        # asked for it (brute force, expiry, reuse, enumeration, takeover: tests/test_phone.py).
        ("GET", "/v1/auth/methods"),
        ("GET", "/v1/languages"),
        ("GET", "/v1/courses/{lang}/path"),
        ("GET", "/v1/courses/{lang}/phrase-of-the-day"),
        ("GET", "/v1/units/{unit_id}/guidebook"),
        ("GET", "/v1/lessons/{lesson_id}"),
        ("GET", "/v1/demo/item"),
        ("GET", "/v1/lexicon"),
        ("GET", "/v1/lexicon/{lexeme_id}"),
        ("GET", "/v1/evals/latest"),
        ("GET", "/v1/evals/runs/{run_id}"),
        ("GET", "/v1/quality"),
        # M7-03: internal only instead (no proxy header, a private address, METRICS_TOKEN when
        # set; anything else is a 404), and not in the OpenAPI document.
        ("GET", "/metrics"),
        # M7-03: browser error reports (sendBeacon: no session needed, no custom header): 4 KB,
        # rate-limited per IP, stored scrubbed.
        ("POST", "/v1/client-errors"),
        # M8-03: the signed, hour-long restore cookie /auth/verify sets for an account scheduled
        # for deletion is the credential (plus CSRF); DELETE only forgets that cookie.
        ("POST", "/v1/me/restore"),
        ("DELETE", "/v1/me/restore"),
        # C-01: what /privacy and /terms show (the contact address and the deletion policy);
        # public by nature, no database.
        ("GET", "/v1/legal"),
        # R-13: a listener's invite link (no account): the 256-bit token in the path is the
        # credential (only its hash is stored); unknown, expired, revoked: the same 404.
        # Rate-limited per IP (tests/test_listening.py).
        ("GET", "/v1/listen/{token}"),
        ("POST", "/v1/listen/{token}/answers"),
    }
)
# State-changing routes without the CSRF header (docs/05 → Session and auth).
CSRF_EXEMPT: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/v1/session/guest"),
        ("POST", "/v1/auth/verify"),
        ("POST", "/v1/client-errors"),  # M7-03: sendBeacon can't send the header
        # R-13: no session, so no CSRF cookie; the token is the credential (as /auth/verify),
        # and the JSON body needs a CORS preflight cross-site.
        ("POST", "/v1/listen/{token}/answers"),
    }
)
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def api_routes(app: FastAPI) -> list[APIRoute]:
    """Every APIRoute, also inside included routers (newer FastAPI keeps them nested)."""
    found: list[APIRoute] = []

    def walk(routes: list[Any]) -> None:
        for route in routes:
            if isinstance(route, APIRoute):
                found.append(route)
            elif hasattr(route, "original_router"):
                walk(route.original_router.routes)

    walk(list(app.router.routes))
    return found


def endpoints(app: FastAPI) -> list[tuple[str, str, APIRoute]]:
    return sorted(
        ((m, r.path, r) for r in api_routes(app) for m in r.methods or ()),
        key=lambda t: (t[1], t[0]),
    )


def dependency_calls(route: APIRoute) -> set[Callable[..., Any]]:
    calls: set[Callable[..., Any]] = set()

    def walk(dep: Any) -> None:
        for sub in dep.dependencies:
            if sub.call is not None:
                calls.add(sub.call)
            walk(sub)

    walk(route.dependant)
    return calls


def fill_path(route: APIRoute) -> str:
    """The route's path with a well-formed dummy value for each path parameter."""
    path = route.path
    for param in route.dependant.path_params:
        annotation: Any = param.field_info.annotation
        if annotation is uuid.UUID:
            value = str(uuid.uuid4())
        elif annotation is int:
            value = "1"
        else:
            value = "x"
        path = path.replace("{" + param.name + "}", value)
    return path


APP = create_app()
ENDPOINTS = endpoints(APP)
PROTECTED = [(m, p, r) for m, p, r in ENDPOINTS if (m, p) not in PUBLIC]
STATE_CHANGING = [(m, p, r) for m, p, r in ENDPOINTS if m not in SAFE_METHODS]


def _ids(rows: list[tuple[str, str, APIRoute]]) -> list[str]:
    return [f"{m} {p}" for m, p, _ in rows]


def test_the_walker_sees_every_route_in_the_openapi_document() -> None:
    documented = {
        (method.upper(), path)
        for path, ops in APP.openapi()["paths"].items()
        for method in ops
        if method.upper() not in {"PARAMETERS"}
    }
    # GET /metrics (M7-03) is left out of the document on purpose (include_in_schema=False).
    walked = {(m, p) for m, p, r in ENDPOINTS if r.include_in_schema}
    assert documented == walked
    assert len(walked) > 50


def test_the_public_allowlist_is_current() -> None:
    walked = {(m, p) for m, p, _ in ENDPOINTS}
    assert walked >= PUBLIC, sorted(PUBLIC - walked)
    assert walked >= CSRF_EXEMPT


@pytest.mark.parametrize(("method", "path", "route"), PROTECTED, ids=_ids(PROTECTED))
def test_every_non_public_route_requires_a_session(method: str, path: str, route: APIRoute) -> None:
    calls = dependency_calls(route)
    assert require_learner in calls, f"{method} {path} is reachable without a session"
    assert optional_learner not in calls, f"{method} {path}: an optional session isn't a check"


@pytest.mark.parametrize(("method", "path", "route"), STATE_CHANGING, ids=_ids(STATE_CHANGING))
def test_every_state_changing_route_checks_csrf(method: str, path: str, route: APIRoute) -> None:
    has_csrf = require_csrf in dependency_calls(route)
    assert has_csrf != ((method, path) in CSRF_EXEMPT), f"{method} {path}"


def test_reviewer_and_admin_routes_check_the_role() -> None:
    for method, path, route in ENDPOINTS:
        calls = dependency_calls(route)
        if path.startswith("/v1/reviewer/"):
            assert require_reviewer in calls, f"{method} {path}"
        if path.startswith("/v1/admin/"):
            assert require_admin in calls, f"{method} {path}"


class _NoDatabase:
    """Stands in for the database session: any use fails the test."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"the database was used ({name}) before the session check")


def _no_database() -> Iterator[_NoDatabase]:
    yield _NoDatabase()


@pytest.fixture(scope="module")
def anonymous() -> TestClient:
    """No session, but a valid CSRF pair, so the session check is what refuses."""
    app = create_app()
    app.dependency_overrides[get_session] = _no_database
    app.dependency_overrides[get_object_store] = InMemoryObjectStore
    app.dependency_overrides[get_transcoder] = lambda: fake_transcode
    client = TestClient(app)
    client.cookies.set("tamka_csrf", "csrf-token")
    client.headers["X-CSRF-Token"] = "csrf-token"
    return client


@pytest.mark.parametrize(("method", "path", "route"), PROTECTED, ids=_ids(PROTECTED))
def test_no_session_is_refused_before_any_query(
    anonymous: TestClient, method: str, path: str, route: APIRoute
) -> None:
    res = anonymous.request(method, fill_path(route))
    assert (res.status_code, res.json()["error"]["code"]) == (401, "auth_required"), res.text


# ───────────── request bodies ─────────────


def test_an_oversized_body_is_refused_before_it_is_read(anonymous: TestClient) -> None:
    big = b"x" * (JSON_BODY_MAX + 1)
    res = anonymous.post("/v1/attempts", content=big, headers={"Content-Type": "application/json"})
    assert (res.status_code, res.json()["error"]["code"]) == (413, "payload_too_large")
    assert res.headers["X-Request-ID"]


def test_a_streamed_body_is_cut_off_at_the_cap(anonymous: TestClient) -> None:
    """No Content-Length (chunked): the bytes received are counted."""

    def chunks() -> Iterator[bytes]:
        for _ in range(8):
            yield b" " * (JSON_BODY_MAX // 4)

    res = anonymous.post(
        "/v1/auth/verify", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert (res.status_code, res.json()["error"]["code"]) == (413, "payload_too_large")


def test_recording_uploads_have_a_larger_cap(anonymous: TestClient) -> None:
    path = f"/v1/reviewer/tasks/{uuid.uuid4()}/recording"
    ok = anonymous.post(path, content=b"\0" * (JSON_BODY_MAX * 4))
    assert ok.status_code == 401  # past the cap; then refused for having no session
    big = anonymous.post(path, content=b"\0" * (UPLOAD_BODY_MAX + 1))
    assert (big.status_code, big.json()["error"]["code"]) == (413, "payload_too_large")


def test_the_studio_import_has_the_largest_cap(anonymous: TestClient) -> None:
    """R-11: an admin's zip of studio takes; refused for having no session before it is read."""
    path = "/v1/admin/audio/studio-import"
    ok = anonymous.post(path, content=b"\0" * (UPLOAD_BODY_MAX * 2))
    assert (ok.status_code, ok.json()["error"]["code"]) == (401, "auth_required")
    big = anonymous.post(path, content=bytes(STUDIO_IMPORT_MAX + 1))  # Content-Length: refused
    assert (big.status_code, big.json()["error"]["code"]) == (413, "payload_too_large")


def test_a_body_without_content_type_is_not_json(anonymous: TestClient) -> None:
    """A cross-site `fetch` with a Blob body sends no Content-Type and needs no CORS preflight;
    FastAPI's strict content type (the default) must keep it from being read as JSON."""
    body = json.dumps({"token": "a" * 43}).encode()
    req = anonymous.build_request("POST", "/v1/auth/verify", content=body)
    req.headers.pop("content-type", None)
    assert "content-type" not in req.headers
    # Parsed as JSON, this would reach the (absent) database and fail differently.
    res = anonymous.send(req)
    assert (res.status_code, res.json()["error"]["code"]) == (400, "validation_error")


# ───────────── logs, outbound calls, limiter memory ─────────────


def test_logs_never_carry_an_email_address() -> None:
    formatter = JsonFormatter()
    try:
        raise ValueError("duplicate key: Key (email)=(wanjiru@example.co.ke) already exists")
    except ValueError:
        record = logging.LogRecord(
            "tamka.errors", logging.ERROR, __file__, 1, "for %s", ("x@y.org",), sys.exc_info()
        )
    record.__dict__["detail"] = "to amina.k+tamka@mail.example.com"  # an `extra` field
    line = json.loads(formatter.format(record))
    text = json.dumps(line)
    assert "@" not in text
    assert line["msg"] == f"for {REDACTED_EMAIL}"
    assert REDACTED_EMAIL in line["exc"] and REDACTED_EMAIL in line["detail"]


def test_database_errors_hide_their_parameters() -> None:
    """Creating the engine connects to nothing, so this needs no database."""
    core_db.get_engine.cache_clear()
    engine = core_db.get_engine()
    try:
        assert engine.hide_parameters is True
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == core_db.POOL_SIZE
        assert engine.pool.timeout() == core_db.POOL_TIMEOUT_S
    finally:
        engine.dispose()
        core_db.get_engine.cache_clear()


def test_storage_calls_time_out_quickly() -> None:
    cfg: Any = client_config()  # botocore's Config sets its options as attributes
    assert cfg.connect_timeout <= 5 and cfg.read_timeout <= 15
    assert cfg.retries == {"max_attempts": 2, "mode": "standard"}


@pytest.mark.parametrize(
    "error", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")], ids=["down", "slow"]
)
def test_resend_network_errors_are_email_errors(error: httpx.HTTPError) -> None:
    """A provider outage is 503 email_unavailable (or a soft failure), never a 500."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    sender = ResendSender(
        "re_test", "x@tamka.test", httpx.Client(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(EmailError) as caught:
        sender.send(magic_link_email("learner@example.com", "http://x"))
    assert "learner@example.com" not in str(caught.value)


def test_rate_limiters_forget_idle_keys() -> None:
    limiter = RateLimiter(limit=1, window_s=10)
    for n in range(100):
        assert limiter.allow(f"ip:{n}", now=0.0)
    assert limiter.keys_held() == 100
    limiter.sweep(now=11.0)
    assert limiter.keys_held() == 0
    assert limiter.allow("ip:1", now=11.0)


# ───────────── with a database: CSRF, roles, languages, limits ─────────────

needs_db = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with (
        loaded_template("tamka_test_security_tpl", FIXTURE_CONTENT) as template,
        scratch_database("tamka_test_security", template=template) as url,
    ):
        eng = create_engine(url)
        yield eng
        eng.dispose()


def client_for(engine: Engine, settings: Settings | None = None) -> TestClient:
    app = create_app()

    def session() -> Iterator[Session]:
        with Session(engine, expire_on_commit=False) as db:
            yield db

    chosen = settings or Settings(session_secret=SECRET, fsrs_fuzzing=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_settings] = lambda: chosen
    app.dependency_overrides[get_object_store] = InMemoryObjectStore
    app.dependency_overrides[get_transcoder] = lambda: fake_transcode
    return TestClient(app)


def signed_in(engine: Engine, email: str, *, csrf: bool = True, **roles: Any) -> TestClient:
    """A client signed in as `email` with roles granted like the admin CLI does:
    `reviewer=["sw"]`, `lead=["sw"]`, `admin=[None]`."""
    with Session(engine) as db:
        for role, langs in roles.items():
            lead = role == "lead"
            for lang in langs:
                grant(db, email, "reviewer" if lead else role, lang, "standard", lead=lead)
        if db.scalar(select(User).where(User.email == email)) is None:
            db.add(User(email=email))
        db.commit()
        user = db.scalar(select(User).where(User.email == email))
        assert user is not None
        user_id = user.id
    c = client_for(engine)
    c.cookies.set(
        "tamka_session", encode_session(Learner("user", user_id), Settings(session_secret=SECRET))
    )
    if csrf:
        c.cookies.set("tamka_csrf", "csrf-token")
        c.headers["X-CSRF-Token"] = "csrf-token"
    return c


def guest_of(engine: Engine, settings: Settings | None = None) -> TestClient:
    c = client_for(engine, settings)
    assert c.post("/v1/session/guest").status_code == 200
    c.headers["X-CSRF-Token"] = c.cookies["tamka_csrf"]
    return c


CSRF_CHECKED = [(m, p, r) for m, p, r in STATE_CHANGING if (m, p) not in CSRF_EXEMPT]


@needs_db
def test_every_state_changing_route_refuses_a_missing_csrf_header(engine: Engine) -> None:
    """Even an admin (who passes every role check) is refused without the header, so nothing a
    cross-site page can make a browser send changes anything."""
    admin = signed_in(engine, "csrf-admin@example.com", csrf=False, admin=[None])
    admin.cookies.set("tamka_csrf", "csrf-token")  # the cookie alone proves nothing
    refused = {}
    for method, path, route in CSRF_CHECKED:
        res = admin.request(method, fill_path(route))
        refused[f"{method} {path}"] = (res.status_code, res.json()["error"]["code"])
    assert refused == dict.fromkeys(refused, (403, "csrf_failed"))
    wrong = admin.post("/v1/auth/logout", headers={"X-CSRF-Token": "not-the-cookie"})
    assert (wrong.status_code, wrong.json()["error"]["code"]) == (403, "csrf_failed")


ADMIN_ROUTES = [(m, p, r) for m, p, r in ENDPOINTS if p.startswith("/v1/admin/")]
REVIEWER_ROUTES = [(m, p, r) for m, p, r in ENDPOINTS if p.startswith("/v1/reviewer/")]


@needs_db
def test_role_matrix(engine: Engine) -> None:
    """Guests and learners: no reviewer or admin route. Reviewers and leads: no admin route."""
    clients = {
        "guest": guest_of(engine),
        "learner": signed_in(engine, "matrix-learner@example.com"),
        "reviewer": signed_in(engine, "matrix-reviewer@example.com", reviewer=["sw"]),
        "lead": signed_in(engine, "matrix-lead@example.com", lead=["sw"]),
    }
    seen: dict[str, tuple[int, str]] = {}
    for who, c in clients.items():
        routes = ADMIN_ROUTES + (REVIEWER_ROUTES if who in ("guest", "learner") else [])
        for method, path, route in routes:
            res = c.request(method, fill_path(route))
            seen[f"{who} {method} {path}"] = (res.status_code, res.json()["error"]["code"])
    assert seen == dict.fromkeys(seen, (403, "forbidden_role"))
    assert len(seen) == 4 * len(ADMIN_ROUTES) + 2 * len(REVIEWER_ROUTES)


@needs_db
def test_a_reviewer_of_one_language_cannot_touch_another(engine: Engine) -> None:
    """A Gĩkũyũ lead acts on Kiswahili tasks, items, words, sign-ups: 403 language_not_assigned
    everywhere, before anything about the target is revealed or changed."""
    with Session(engine) as db:
        task = db.scalars(select(ReviewTask).where(ReviewTask.lang == "sw")).first()
        item = db.scalars(select(Item).where(Item.id.like("sw.%"))).first()
        assert task is not None and item is not None
        signup = ReviewerInterest(email="applicant@example.com", lang="sw", proficiency="native")
        db.add(signup)
        db.commit()
        task_id, item_id, signup_id = task.id, item.id, signup.id
    ki = signed_in(engine, "ki-lead@example.com", lead=["ki"])
    audio: dict[str, Any] = {
        "content": b"\x1a\x45\xdf\xa3" + b"\0" * 64,  # EBML (WebM) magic bytes
        "headers": {"Content-Type": "audio/webm"},
    }
    calls: list[tuple[str, str, dict[str, Any]]] = [
        ("GET", "/v1/reviewer/queue?lang=sw", {}),
        ("GET", f"/v1/reviewer/tasks/{task_id}", {}),
        ("POST", f"/v1/reviewer/tasks/{task_id}/decision", {"json": {"decision": "approve"}}),
        ("POST", f"/v1/reviewer/tasks/{task_id}/recording", audio),
        ("GET", f"/v1/reviewer/items/{item_id}/voice", {}),
        ("POST", f"/v1/reviewer/items/{item_id}/recording", audio),
        ("GET", "/v1/reviewer/lexemes/sw.habari/voice", {}),
        ("POST", "/v1/reviewer/lexemes/sw.habari/recording", audio),
        ("POST", "/v1/reviewer/lexemes", {"json": {"lang": "sw", "text": "x", "gloss_en": "y"}}),
        ("GET", "/v1/reviewer/needs-audio?lang=sw", {}),
        ("GET", "/v1/reviewer/applications?lang=sw", {}),
        ("POST", f"/v1/reviewer/applications/{signup_id}/invite", {"json": {}}),
        ("POST", f"/v1/reviewer/applications/{signup_id}/decline", {"json": {}}),
        # R-14: lesson sign-off (lead-only; a lead of another language gets nothing either).
        ("GET", "/v1/reviewer/lessons?lang=sw", {}),
        ("GET", "/v1/reviewer/lessons/sw.u02.l02", {}),
        ("POST", "/v1/reviewer/lessons/sw.u02.l02/signoff", {"json": {"etag": "x"}}),
    ]
    seen = {}
    for method, url, kw in calls:
        res = ki.request(method, url, **kw)
        seen[f"{method} {url}"] = (res.status_code, res.json()["error"]["code"])
    assert seen == dict.fromkeys(seen, (403, "language_not_assigned"))
    with Session(engine) as db:
        assert db.get(ReviewerInterest, signup_id) is not None  # nothing was declined


@needs_db
def test_new_guest_sessions_are_rate_limited_per_ip(engine: Engine) -> None:
    settings = Settings(session_secret=SECRET, guest_sessions_per_hour=2)
    first = guest_of(engine, settings)
    guest_of(engine, settings)
    res = client_for(engine, settings).post("/v1/session/guest")
    assert (res.status_code, res.json()["error"]["code"]) == (429, "rate_limited")
    # An existing guest asking again creates nothing and isn't counted.
    assert first.post("/v1/session/guest").status_code == 200


@needs_db
def test_attempts_are_rate_limited_per_learner(engine: Engine) -> None:
    settings = Settings(session_secret=SECRET, attempts_per_hour=3)
    guest = guest_of(engine, settings)
    body = {
        "item_id": "sw.u99.l99.i99",
        "item_revision": 1,
        "context": "lesson",
        "answer": {"choice": 0},
    }
    codes = [guest.post("/v1/attempts", json=body).status_code for _ in range(4)]
    assert codes == [404, 404, 404, 429]
    assert guest_of(engine, settings).post("/v1/attempts", json=body).status_code == 404


@needs_db
def test_reports_are_rate_limited_per_ip(engine: Engine) -> None:
    """Fresh guests can't multiply the per-learner cap (three reporters pull an item)."""
    settings = Settings(session_secret=SECRET, reports_per_day_per_ip=2)
    with Session(engine) as db:
        item = db.scalars(select(Item).where(Item.id.like("sw.%"))).first()
        assert item is not None
        item_id = item.id
    body = {"item_id": item_id, "reason": "spelling"}
    codes = [guest_of(engine, settings).post("/v1/reports", json=body) for _ in range(3)]
    assert [r.status_code for r in codes] == [201, 201, 429]
