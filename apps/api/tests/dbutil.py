"""Helpers for tests that need their own throwaway Postgres database."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, make_url, text

from tamka.core.settings import get_settings

API_DIR = Path(__file__).resolve().parents[1]


@contextmanager
def scratch_database(name: str) -> Iterator[str]:
    """Create an empty database, yield its URL, drop it. The name gets the process id appended so
    concurrent test runs (e.g. two terminals, or CI shards) never share a database."""
    name = f"{name}_{os.getpid()}"
    base = make_url(get_settings().database_url)
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    url = base.set(database=name)
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield url.render_as_string(hide_password=False)
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def alembic_config(url: str) -> Config:
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    cfg.attributes["configure_logger"] = False
    return cfg
