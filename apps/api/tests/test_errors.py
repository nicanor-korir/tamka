"""The error envelope from docs/05-API.md → Error format."""

import re

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from tamka.core.errors import ApiError
from tamka.main import create_app

ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")


def _app_with_probe_routes() -> FastAPI:
    app = create_app()

    class Body(BaseModel):
        answer: str

    @app.get("/_probe/not-found")
    def not_found() -> None:
        raise ApiError(404, "item_not_found", "Item ki.u01.l01.i09 does not exist")

    @app.post("/_probe/validate")
    def validate(body: Body) -> Body:
        return body

    @app.get("/_probe/boom")
    def boom() -> None:
        raise RuntimeError("secret internal detail")

    return app


client = TestClient(_app_with_probe_routes(), raise_server_exceptions=False)


def _assert_envelope(body: dict[str, object], code: str) -> dict[str, str]:
    assert set(body) == {"error"}
    err = body["error"]
    assert isinstance(err, dict)
    assert set(err) == {"code", "message", "request_id"}
    assert err["code"] == code
    assert ULID.match(err["request_id"])
    return err


def test_api_error_uses_envelope() -> None:
    res = client.get("/_probe/not-found")
    assert res.status_code == 404
    err = _assert_envelope(res.json(), "item_not_found")
    assert err["message"] == "Item ki.u01.l01.i09 does not exist"
    assert res.headers["x-request-id"] == err["request_id"]


def test_unknown_route_is_not_found_envelope() -> None:
    res = client.get("/nope")
    assert res.status_code == 404
    _assert_envelope(res.json(), "not_found")


def test_validation_error_is_400() -> None:
    res = client.post("/_probe/validate", json={"wrong": 1})
    assert res.status_code == 400
    err = _assert_envelope(res.json(), "validation_error")
    assert "answer" in err["message"]


def test_unhandled_error_hides_details() -> None:
    res = client.get("/_probe/boom")
    assert res.status_code == 500
    err = _assert_envelope(res.json(), "internal_error")
    assert "secret" not in err["message"]


def test_incoming_request_id_is_echoed() -> None:
    rid = "01JDQ0Z6Y8D6KXG3W0K3T8S2QF"
    res = client.get("/_probe/not-found", headers={"X-Request-ID": rid})
    assert res.json()["error"]["request_id"] == rid


def test_bad_incoming_request_id_is_replaced() -> None:
    res = client.get("/health", headers={"X-Request-ID": "<script>"})
    assert ULID.match(res.headers["x-request-id"])
