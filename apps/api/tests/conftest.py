import os

import pytest
from sqlalchemy.exc import SQLAlchemyError

from tamka.core import db


def _db_available() -> bool:
    try:
        db.ping()
    except SQLAlchemyError:
        return False
    return True


@pytest.fixture(autouse=True)
def _fresh_ip_limits() -> None:
    """S-01's per-IP and per-learner limits are process-wide, and every TestClient is the same
    IP ("testclient"): start each test with empty windows."""
    from tamka.auth.session import guest_limiter
    from tamka.lessons.api import attempt_limiter
    from tamka.trust.api import report_ip_limiter

    for limiter in (guest_limiter, attempt_limiter, report_ip_limiter):
        limiter.reset()


@pytest.fixture(scope="session")
def require_db() -> None:
    """Tests that need Postgres. In CI a missing db is a failure; locally it's a skip."""
    if _db_available():
        return
    if os.environ.get("CI"):
        pytest.fail("DATABASE_URL is unreachable in CI")
    pytest.skip("Postgres not reachable; run `docker compose up -d db`")
