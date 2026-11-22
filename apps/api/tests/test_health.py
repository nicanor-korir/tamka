from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from tamka.main import create_app

client = TestClient(create_app())


def test_health_ok() -> None:
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


@pytest.mark.usefixtures("require_db")
def test_ready_connects_to_database() -> None:
    res = client.get("/health/ready")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "checks": {"db": "ok"}}


def test_ready_reports_unavailable_db() -> None:
    err = OperationalError("SELECT 1", {}, Exception("down"))
    with patch("tamka.core.db.ping", side_effect=err):
        res = client.get("/health/ready")
    assert res.status_code == 503
    assert res.json()["checks"]["db"] == "error"
