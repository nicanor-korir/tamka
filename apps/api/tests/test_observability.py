"""M7-03 observability without a database: scrubbing, JSON logs, request metrics, the internal
/metrics endpoint, error capture and the browser error beacon, the error-reporter seam and the
analytics actor key. Database-backed checks: tests/test_analytics.py."""

import json
import logging
import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tamka.analytics.events import (
    actor_key,
    answer_bucket,
    device_class,
    key_window,
    session_bucket,
)
from tamka.analytics.usage import queries
from tamka.auth.session import Learner, encode_session
from tamka.core.db import get_session
from tamka.core.logging import JsonFormatter
from tamka.core.scrub import fingerprint, route_template, scrub, scrub_message
from tamka.core.settings import Settings, get_settings
from tamka.main import create_app
from tamka.models import ErrorEvent
from tamka.observability import api as obs_api
from tamka.observability.errors import NoopReporter, reporter_for
from tamka.observability.metrics import REGISTRY, Metrics, percentile

SECRET = "test-secret-at-least-16"
EMAIL = "wanjiru.k+tamka@example.co.ke"


# ───────────── scrubbing ─────────────


def test_scrub_removes_emails_credentials_tokens_and_ips() -> None:
    session = encode_session(Learner("guest", uuid.uuid4()), Settings(session_secret=SECRET))
    line = (
        f"failed for {EMAIL} cookie tamka_session={session}; Authorization: Bearer abc.def-123 "
        f"url=https://s3/x?X-Amz-Signature=deadbeef&token=magic123 token: 'q' "
        f"password=hunter2 from 203.0.113.9 and 2001:db8:0:0:0:0:0:1 raw {session}"
    )
    out = scrub(line)
    for leaked in (EMAIL, session, "abc.def-123", "deadbeef", "magic123", "hunter2", "203.0.113.9"):
        assert leaked not in out, leaked
    assert "2001:db8" not in out
    assert "[email]" in out and "[ip]" in out and "[token]" in out and "Bearer [redacted]" in out
    # The server's own network isn't personal: kept, so a database connection error stays useful.
    internal = "connection to 172.18.0.3:5432 from 127.0.0.1 on 0.0.0.0 via 10.1.2.3"
    assert scrub(internal) == internal


def test_scrub_keeps_what_operators_need() -> None:
    kept = (
        "request 01JDQ0Z6Y8D6KXG3W0K3T8S2QF item sw.u01.l01.i03 lesson kln-nandi.u01.l02 "
        "subject " + "a" * 64 + " at 2026-11-24T12:30:45.123+00:00 in tamka.lessons.service "
        "code=item_not_found KeyError: 'item_id' duplicate key value"
    )
    assert scrub(kept) == kept


def test_scrub_message_is_stricter_and_short() -> None:
    uid = str(uuid.uuid4())
    out = scrub_message(
        f"user {uid} hit /v1/me/export?format=json&email={EMAIL} code 0712345678 "
        f"hash {'f' * 40}\n  twice " + "x" * 400
    )
    assert uid not in out and EMAIL not in out and "0712345678" not in out
    assert "[id]" in out and "/v1/me/export?[query]" in out and "[n]" in out and "[hex]" in out
    assert "\n" not in out and len(out) == 300


def test_route_template_and_fingerprint_group_similar_errors() -> None:
    assert route_template("/lesson/sw.u01.l01?token=x#3") == "/lesson/:id"
    assert route_template("/admin/usage") == "/admin/usage"
    assert route_template(f"/x/{EMAIL}/y") == "/x/:id/y"
    assert route_template("") == "/"
    a = fingerprint("web", "error", "item 12 failed: 'abc'", "/lesson/:id")
    assert re.fullmatch(r"[0-9a-f]{16}", a)
    assert a == fingerprint("web", "error", "item 345 failed: 'xyz'", "/lesson/:id")
    assert a != fingerprint("web", "error", "item 12 failed: 'abc'", "/review")
    assert a != fingerprint("api", "error", "item 12 failed: 'abc'", "/lesson/:id")


def test_json_log_lines_are_scrubbed_and_carry_the_request_id() -> None:
    record = logging.LogRecord("tamka.errors", logging.ERROR, __file__, 1, "for %s", (EMAIL,), None)
    record.request_id = "01JDQ0Z6Y8D6KXG3W0K3T8S2QF"
    record.detail = f"Key (email)=({EMAIL}) already exists"
    try:
        raise RuntimeError(f"boom token=secret-value {EMAIL}")
    except RuntimeError:
        import sys

        record.exc_info = sys.exc_info()
    line = JsonFormatter().format(record)
    data = json.loads(line)
    assert EMAIL not in line and "secret-value" not in line
    assert data["msg"] == "for [email]"
    assert data["request_id"] == "01JDQ0Z6Y8D6KXG3W0K3T8S2QF"
    assert "[email]" in data["detail"] and "token=[redacted]" in data["exc"]


# ───────────── request metrics ─────────────


def test_metrics_count_route_templates_and_render_prometheus() -> None:
    m = Metrics()
    for i in range(10):
        m.observe("GET", "/v1/lessons/{lesson_id}", 200, 0.004 * (i + 1))
    m.observe("POST", "/v1/attempts", 400, 0.02)
    m.observe("POST", "/v1/attempts", 500, 3.0)
    m.observe("BREW", "", 404, 0.001)
    top = m.summary()[0]
    assert (top.method, top.route, top.requests, top.samples) == (
        "GET",
        "/v1/lessons/{lesson_id}",
        10,
        10,
    )
    assert (top.p50_ms, top.p95_ms) == (20.0, 40.0)
    attempts = next(r for r in m.summary() if r.route == "/v1/attempts")
    assert (attempts.errors_4xx, attempts.errors_5xx) == (1, 1)
    assert any(r.route == "unmatched" and r.method == "OTHER" for r in m.summary())
    text = m.render("0.1.0")
    assert "# TYPE tamka_http_requests_total counter" in text
    assert 'tamka_http_requests_total{method="POST",route="/v1/attempts",status="5xx"} 1' in text
    base = 'method="GET",route="/v1/lessons/{lesson_id}"'
    assert f'tamka_http_request_duration_seconds_bucket{{{base},le="0.005"}} 1' in text
    assert f'tamka_http_request_duration_seconds_bucket{{{base},le="0.025"}} 6' in text
    assert f'tamka_http_request_duration_seconds_bucket{{{base},le="+Inf"}} 10' in text
    assert f"tamka_http_request_duration_seconds_count{{{base}}} 10" in text
    assert 'tamka_build_info{version="0.1.0"} 1' in text
    assert text.endswith("\n")
    assert percentile([], 0.5) is None


def probe_app() -> FastAPI:
    app = create_app()

    @app.get("/_probe/items/{item_id}")
    def probe_item(item_id: str) -> dict[str, str]:
        return {"id": item_id}

    @app.get("/_probe/boom/{n}")
    def boom(n: int) -> None:
        raise RuntimeError(f"failed {n} for {EMAIL} with token=abc123")

    return app


def test_the_middleware_records_templates_never_raw_paths() -> None:
    REGISTRY.reset()
    client = TestClient(probe_app())
    client.get("/_probe/items/sw.u01.l01.i03?email=x")
    client.get("/_probe/items/another")
    client.get(f"/no/such/{EMAIL}")
    routes = {(r.method, r.route): r for r in REGISTRY.summary()}
    assert routes[("GET", "/_probe/items/{item_id}")].requests == 2
    assert routes[("GET", "unmatched")].requests == 1
    assert not any(EMAIL in route or "sw.u01" in route for _, route in routes)


# ───────────── /metrics is internal ─────────────


def metrics_client(host: str, **settings: Any) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(session_secret=SECRET, **settings)
    return TestClient(app, client=(host, 50000))


def test_metrics_only_from_inside_the_network() -> None:
    inside = metrics_client("127.0.0.1")
    res = inside.get("/metrics")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/plain; version=0.0.4")
    assert "tamka_http_requests_total" in res.text
    assert metrics_client("172.18.0.5").get("/metrics").status_code == 200  # Docker network
    # Public: the Next proxy and Caddy add X-Forwarded-For; a public peer; the test client's name.
    for client, headers in (
        (inside, {"X-Forwarded-For": "198.51.100.7"}),
        (inside, {"Forwarded": "for=198.51.100.7"}),
        (metrics_client("41.90.64.1"), {}),  # a public address
        (metrics_client("testclient"), {}),
    ):
        res = client.get("/metrics", headers=headers)
        assert (res.status_code, res.json()["error"]["code"]) == (404, "not_found")
    assert "/metrics" not in inside.get("/openapi.json").text


def test_metrics_token_when_set() -> None:
    client = metrics_client("10.0.0.4", metrics_token="scrape-token-123")
    assert client.get("/metrics").status_code == 404
    assert client.get("/metrics", headers={"Authorization": "Bearer nope"}).status_code == 404
    ok = client.get("/metrics", headers={"Authorization": "Bearer scrape-token-123"})
    assert ok.status_code == 200


# ───────────── errors: capture, beacon, reporter ─────────────


class FakeSession:
    def __init__(self) -> None:
        self.added: list[object] = []
        self.commits = 0

    def add(self, obj: object) -> None:
        self.added.append(obj)

    def commit(self) -> None:
        self.commits += 1


def capturing(app: FastAPI, **settings: Any) -> FakeSession:
    fake = FakeSession()

    def session() -> Iterator[FakeSession]:
        yield fake

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_settings] = lambda: Settings(
        session_secret=SECRET, tag="0123456789abcdef0123456789abcdef01234567", **settings
    )
    return fake


def test_an_unhandled_error_is_logged_stored_scrubbed_and_hidden(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = probe_app()
    fake = capturing(app)
    client = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level(logging.ERROR, logger="tamka.errors"):
        res = client.get("/_probe/boom/42")
    assert res.status_code == 500
    err = res.json()["error"]
    assert err["code"] == "internal_error" and EMAIL not in res.text
    [row] = fake.added
    assert isinstance(row, ErrorEvent) and fake.commits == 1
    assert (row.source, row.kind, row.route, row.status) == (
        "api",
        "RuntimeError",
        "/_probe/boom/{n}",
        500,
    )
    assert row.message == "failed 42 for [email] with token=[redacted]"
    assert row.request_id == err["request_id"] and row.release == "0123456789ab"
    [logged] = [r for r in caplog.records if r.getMessage() == "unhandled error"]
    assert logged.__dict__["fingerprint"] == row.fingerprint
    assert EMAIL not in JsonFormatter().format(logged)


def test_a_broken_error_store_never_breaks_the_response() -> None:
    app = probe_app()

    def broken() -> Iterator[Any]:
        raise RuntimeError("database down")
        yield  # pragma: no cover

    app.dependency_overrides[get_session] = broken
    res = TestClient(app, raise_server_exceptions=False).get("/_probe/boom/1")
    assert (res.status_code, res.json()["error"]["code"]) == (500, "internal_error")


@pytest.fixture
def beacon() -> Iterator[tuple[TestClient, FakeSession]]:
    obs_api.client_error_limiter.reset()
    obs_api.client_error_total.reset()
    app = create_app()
    fake = capturing(app, client_errors_per_hour=3)
    yield TestClient(app), fake
    obs_api.client_error_limiter.reset()
    obs_api.client_error_total.reset()


def test_browser_errors_are_scrubbed_templated_and_need_no_session(
    beacon: tuple[TestClient, FakeSession],
) -> None:
    client, fake = beacon
    uid = str(uuid.uuid4())
    res = client.post(
        "/v1/client-errors",
        json={
            "kind": "render",
            "message": f"Cannot load {uid} for {EMAIL}",
            "route": "/lesson/sw.u01.l01?token=abc",
            "release": "0123456789ab",
            "stack": "at secret (file.js:1)",
            "url": "https://tamka.example/?email=x",
        },
    )
    assert res.status_code == 204 and res.content == b""
    [row] = fake.added
    assert isinstance(row, ErrorEvent)
    assert (row.source, row.kind, row.route, row.release, row.status) == (
        "web",
        "render",
        "/lesson/:id",
        "0123456789ab",
        None,
    )
    assert row.message == "Cannot load [id] for [email]"
    # A text/plain beacon works too; a release that isn't id-shaped is dropped.
    res = client.post(
        "/v1/client-errors",
        content=json.dumps({"message": "x", "release": "<script>"}),
        headers={"Content-Type": "text/plain;charset=UTF-8"},
    )
    assert res.status_code == 204
    second = fake.added[1]
    assert isinstance(second, ErrorEvent) and second.release is None


def test_browser_errors_are_capped_and_rate_limited(beacon: tuple[TestClient, FakeSession]) -> None:
    client, fake = beacon
    big = client.post("/v1/client-errors", content=b"{" + b" " * 5000 + b"}")
    assert (big.status_code, big.json()["error"]["code"]) == (413, "payload_too_large")
    bad = client.post("/v1/client-errors", content=b"not json")
    assert (bad.status_code, bad.json()["error"]["code"]) == (400, "validation_error")
    wrong = client.post("/v1/client-errors", json={"kind": "keylogger", "message": "x"})
    assert wrong.status_code == 400
    # Three a client per hour in this test (CLIENT_ERRORS_PER_HOUR), already used above.
    over = client.post("/v1/client-errors", json={"message": "x"})
    assert (over.status_code, over.json()["error"]["code"]) == (429, "rate_limited")
    assert fake.added == []


def test_no_vendor_by_default_and_a_dsn_without_an_adapter_stays_first_party(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reporter_for.cache_clear()
    assert isinstance(reporter_for(""), NoopReporter)
    with caplog.at_level(logging.WARNING, logger="tamka.errors"):
        reporter = reporter_for("https://key@sentry.example/1")
    assert reporter.name == "none"
    assert any("no error-tracking adapter" in r.getMessage() for r in caplog.records)
    assert "key@sentry" not in caplog.text
    reporter_for.cache_clear()


# ───────────── analytics: actor keys, buckets, queries ─────────────


def test_actor_keys_are_pseudonymous_and_rotate() -> None:
    settings = Settings(session_secret=SECRET, analytics_secret="analytics-secret-1")
    learner = Learner("user", uuid.uuid4())
    at = datetime(2026, 11, 24, 12, tzinfo=UTC)
    key = actor_key(settings, learner, at)
    assert re.fullmatch(r"[0-9a-f]{32}", key)
    assert learner.id.hex not in key and str(learner.id) not in key
    assert key == actor_key(settings, learner, at + timedelta(hours=1))  # same window
    window = key_window(30, at)
    next_window = datetime.fromtimestamp((window + 1) * 30 * 86_400, UTC)
    assert key != actor_key(settings, learner, next_window)  # rotated
    assert key != actor_key(settings, Learner("guest", learner.id), at)
    other_secret = Settings(session_secret=SECRET, analytics_secret="analytics-secret-2")
    assert key != actor_key(other_secret, learner, at)
    never = Settings(session_secret=SECRET, analytics_key_rotation_days=0)
    assert actor_key(never, learner, at) == actor_key(never, learner, at + timedelta(days=900))
    # Without ANALYTICS_SECRET the key is derived from SESSION_SECRET, never the secret itself.
    derived = Settings(session_secret=SECRET)
    assert derived.analytics_key != SECRET.encode() and len(derived.analytics_key) == 32


def test_device_class_and_buckets() -> None:
    iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148"
    assert device_class(iphone) == "mobile"
    assert device_class("Mozilla/5.0 (X11; Linux x86_64) Chrome/140") == "desktop"
    assert device_class(None) is None
    assert device_class("Mozilla/5.0 (X11; Linux x86_64)", "?1") == "mobile"
    assert [answer_bucket(ms) for ms in (None, 0, 1999, 2000, 9999, 29_999, 30_000)] == [
        None,
        "0-2s",
        "0-2s",
        "2-5s",
        "5-10s",
        "10-30s",
        "30s+",
    ]
    assert [session_bucket(int(m * 60_000)) for m in (0, 1, 2.9, 4, 9, 19, 20, 300)] == [
        "0-1m",
        "1-3m",
        "1-3m",
        "3-5m",
        "5-10m",
        "10-20m",
        "20m+",
        "20m+",
    ]


def test_the_documented_queries_are_the_ones_the_api_runs() -> None:
    named = queries()
    assert set(named) == {
        "lesson_completion_by_lang_day",
        "lesson_completion_by_lesson",
        "answer_accuracy_by_item_type",
        "answer_accuracy_by_lang",
        "review_completion_by_lang",
        "reports_per_100_lessons_by_lang",
        "learners",
    }
    for name, sql in named.items():
        assert ":since" in sql and ":until" in sql, name
        assert "analytics_events" in sql and "--" not in sql, name
        assert not re.search(r"\b(email|user_id|guest_id)\b", sql), name
