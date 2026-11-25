"""Database engine and session factory (SQLAlchemy 2.x)."""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from tamka.core.settings import get_settings

POOL_SIZE = 5
MAX_OVERFLOW = 10
POOL_TIMEOUT_S = 10
CONNECT_TIMEOUT_S = 5


@lru_cache
def get_engine() -> Engine:
    """S-01: bounded and fail-fast. At most POOL_SIZE + MAX_OVERFLOW connections per process; a
    request waits at most POOL_TIMEOUT_S for one; connecting gives up after CONNECT_TIMEOUT_S (so
    /health/ready answers 503 instead of hanging); and errors never carry the statement's
    parameters (emails, answers), so a logged database error holds no personal data."""
    return create_engine(
        get_settings().database_url,
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
        pool_timeout=POOL_TIMEOUT_S,
        hide_parameters=True,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_S},
    )


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    with factory() as session:
        yield session


def ping() -> None:
    """Raise if the database is unreachable."""
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))
