"""P4: units built by `python -m tamka_ml.units` stay out of /learn until reviewers verify them.

The content is the frozen fixture plus the builder's golden output (ml/tests/fixtures/units): a
Nandi "Family" unit of `pending_review` template items made from Hollis 1909 words (lines copied
verbatim, marked verified for the test). The learning path must not show a unit or lesson
without servable items (no empty lessons), and a word that isn't verified keeps its items out.
"""

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from alembic import command
from tamka.content.load import load_content
from tamka.storage import InMemoryObjectStore
from tests.dbutil import FIXTURE_CONTENT, alembic_config, scratch_database
from tests.test_lessons_api import make_client

pytestmark = pytest.mark.usefixtures("require_db")

REPO = Path(__file__).resolve().parents[3]
UNITS = REPO / "ml" / "tests" / "fixtures" / "units"
UNIT = "kln-nandi.u06"


@pytest.fixture(scope="module")
def engine(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Engine]:
    root = tmp_path_factory.mktemp("p4") / "content"
    shutil.copytree(FIXTURE_CONTENT, root)
    lexicon = root / "lexicon" / "kln-nandi.jsonl"
    lines = lexicon.read_text(encoding="utf-8").rstrip("\n") + "\n"
    lexicon.write_text(lines + (UNITS / "kln-nandi-hollis.jsonl").read_text("utf-8"), "utf-8")
    shutil.copy(UNITS / "kln-nandi" / "unit-06-family.json", root / "kln-nandi")
    with scratch_database("tamka_test_p4_units") as url:
        command.upgrade(alembic_config(url), "head")
        eng = create_engine(url)
        with Session(eng) as db:
            load_content(db, root)
            db.commit()
        yield eng
        eng.dispose()


@pytest.fixture
def client(engine: Engine) -> TestClient:
    return make_client(engine, InMemoryObjectStore(), pending=False)


def path_units(client: TestClient) -> dict[str, list[str]]:
    body = client.get("/v1/courses/kln-nandi/path").json()
    return {u["id"]: [ls["id"] for ls in u["lessons"]] for u in body["units"]}


def run(engine: Engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.execute(text(sql))


def test_pending_template_unit_is_not_on_the_path(client: TestClient, engine: Engine) -> None:
    with Session(engine) as db:
        lessons = db.scalar(text(f"SELECT count(*) FROM lessons WHERE unit_id = '{UNIT}'"))
        pending = db.scalar(
            text(
                f"SELECT count(*) FROM items WHERE lesson_id LIKE '{UNIT}.%' "
                "AND trust <> 'verified'"
            )
        )
    assert lessons == 3 and pending and pending > 0  # loaded, all pending
    units = path_units(client)
    assert UNIT not in units and "kln-nandi.u01" in units  # hidden, not an empty unit
    lesson = client.get(f"/v1/lessons/{UNIT}.l01").json()
    assert lesson["items"] == []  # and nothing to play if someone opens the URL


def test_a_verified_lesson_shows_alone_and_the_word_gate_still_applies(
    client: TestClient, engine: Engine
) -> None:
    run(engine, f"UPDATE items SET trust = 'verified' WHERE lesson_id = '{UNIT}.l01'")
    try:
        assert path_units(client)[UNIT] == [f"{UNIT}.l01"]  # the pending lessons stay hidden
        served = {i["id"] for i in client.get(f"/v1/lessons/{UNIT}.l01").json()["items"]}
        assert served and all(i.startswith(f"{UNIT}.l01.") for i in served)

        # A word sent back to review takes its items out; with every word of the lesson pending,
        # the lesson and then the unit disappear again (no empty lesson, no empty unit).
        run(engine, "UPDATE lexemes SET trust = 'pending_review' WHERE id = 'kln-nandi.lakwet'")
        after = {i["id"] for i in client.get(f"/v1/lessons/{UNIT}.l01").json()["items"]}
        assert after and after < served
        run(
            engine,
            "UPDATE lexemes SET trust = 'pending_review' "
            "WHERE id IN ('kln-nandi.kwanda', 'kln-nandi.chereret')",
        )
        assert client.get(f"/v1/lessons/{UNIT}.l01").json()["items"] == []
        assert UNIT not in path_units(client)
    finally:
        run(engine, f"UPDATE items SET trust = 'pending_review' WHERE lesson_id = '{UNIT}.l01'")
        run(
            engine,
            "UPDATE lexemes SET trust = 'verified' WHERE id IN "
            "('kln-nandi.lakwet', 'kln-nandi.kwanda', 'kln-nandi.chereret')",
        )
