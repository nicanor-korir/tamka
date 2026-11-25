import json
import logging

import pytest
from fastapi.testclient import TestClient

from tamka.core.logging import JsonFormatter
from tamka.core.settings import Settings, get_settings
from tamka.main import create_app

client = TestClient(create_app())


def test_openapi_docs_served() -> None:
    assert client.get("/docs").status_code == 200
    spec = client.get("/openapi.json").json()
    assert spec["info"]["title"] == "Tamka API"
    assert "/health" in spec["paths"]


def test_cors_allows_web_origin() -> None:
    res = client.options(
        "/health",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
    )
    assert res.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert res.headers["access-control-allow-credentials"] == "true"


def test_cors_rejects_other_origin() -> None:
    res = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in res.headers


def test_json_formatter_emits_one_json_object() -> None:
    record = logging.LogRecord("tamka", logging.INFO, __file__, 1, "hello %s", ("ĩ",), None)
    record.status = 200
    line = JsonFormatter().format(record)
    data = json.loads(line)
    assert data["msg"] == "hello ĩ"
    assert data["level"] == "info"
    assert data["status"] == 200
    assert "ts" in data


def test_access_log_has_request_id_and_no_query(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="tamka.access"):
        res = client.get("/health?email=someone@example.com")
    rec = next(r for r in caplog.records if r.name == "tamka.access")
    assert rec.path == "/health"  # type: ignore[attr-defined]
    assert rec.request_id == res.headers["x-request-id"]  # type: ignore[attr-defined]
    assert "example.com" not in rec.getMessage()


def test_legal_gives_the_contact_and_the_deletion_policy() -> None:
    """C-01: GET /v1/legal, public, for /privacy and /terms: CONTACT_EMAIL, else the sender."""
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        email_from="Tamka <hello@tamka.example>"
    )
    got = TestClient(app).get("/v1/legal").json()
    assert got == {
        "contact_email": "hello@tamka.example",
        "deletion_grace_days": 30,
        "deletion_final_action": "retain",
    }
    app.dependency_overrides[get_settings] = lambda: Settings(
        contact_email="privacy@tamka.example", account_deletion_final_action="anonymise"
    )
    got = TestClient(app).get("/v1/legal").json()
    assert (got["contact_email"], got["deletion_final_action"]) == (
        "privacy@tamka.example",
        "anonymise",
    )
