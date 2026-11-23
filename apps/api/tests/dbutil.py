"""Helpers for tests that need their own throwaway Postgres database."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, make_url, text

from tamka.core.settings import get_settings

API_DIR = Path(__file__).resolve().parents[1]
# Frozen test copy of content/ (see tests/fixtures/README.md); the live tree is LIVE_CONTENT.
FIXTURE_CONTENT = API_DIR / "tests" / "fixtures" / "content"
LIVE_CONTENT = API_DIR.parent.parent / "content"


@contextmanager
def scratch_database(name: str, template: str | None = None) -> Iterator[str]:
    """Create an empty database (or a copy of `template`, a database URL), yield its URL, drop it.
    The name gets the process id appended so concurrent test runs never share a database."""
    name = f"{name}_{os.getpid()}"
    base = make_url(get_settings().database_url)
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    url = base.set(database=name)
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        if template is None:
            conn.execute(text(f'CREATE DATABASE "{name}"'))
        else:
            source = make_url(template).database
            conn.execute(text(f'CREATE DATABASE "{name}" TEMPLATE "{source}"'))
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


@contextmanager
def loaded_template(name: str, content: Path) -> Iterator[str]:
    """A migrated database with `content` loaded, to copy per test with
    scratch_database(..., template=url). Copying is ~100x faster than migrating and loading."""
    from sqlalchemy.orm import Session

    from alembic import command
    from tamka.content.load import load_content

    with scratch_database(name) as url:
        command.upgrade(alembic_config(url), "head")
        engine = create_engine(url)
        with Session(engine) as db:
            load_content(db, content)
            db.commit()
        engine.dispose()  # a template must have no open connections
        yield url
