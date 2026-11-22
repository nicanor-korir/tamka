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


@pytest.fixture(scope="session")
def require_db() -> None:
    """Tests that need Postgres. In CI a missing db is a failure; locally it's a skip."""
    if _db_available():
        return
    if os.environ.get("CI"):
        pytest.fail("DATABASE_URL is unreachable in CI")
    pytest.skip("Postgres not reachable; run `docker compose up -d db`")
