"""M1-01: migrations upgrade and downgrade cleanly, and match the SQLAlchemy models."""

from collections.abc import Iterator

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.exc import DBAPIError

from alembic import command
from tamka.models import Base
from tests.dbutil import API_DIR, alembic_config, scratch_database

pytestmark = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def migrated() -> Iterator[tuple[str, Engine]]:
    with scratch_database("tamka_test_migrations") as url:
        command.upgrade(alembic_config(url), "head")
        engine = create_engine(url)
        yield url, engine
        engine.dispose()


def test_models_match_migrated_schema(migrated: tuple[str, Engine]) -> None:
    _, engine = migrated
    with engine.connect() as conn:
        diffs = compare_metadata(
            MigrationContext.configure(conn, opts={"compare_server_default": True}), Base.metadata
        )
    assert diffs == []


def test_every_table_in_reference_schema_exists(migrated: tuple[str, Engine]) -> None:
    _, engine = migrated
    tables = set(inspect(engine).get_table_names())
    expected = {
        "users", "guests", "user_roles", "reviewer_languages", "magic_links", "languages",
        "units", "lessons", "items", "item_revisions", "item_lexemes", "lexemes",
        "audio_assets", "enrolments", "lesson_completions", "attempts", "cards", "review_logs",
        "review_tasks", "review_decisions", "reports", "eval_runs", "eval_results",
        "model_routes", "generation_calibrations", "word_probe_runs",
        "analytics_events", "error_events",  # M7-03
    }  # fmt: skip
    assert expected <= tables


def test_attempts_are_append_only(migrated: tuple[str, Engine]) -> None:
    _, engine = migrated
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO languages VALUES ('sw','Kiswahili','core','lang-swahili')"))
        conn.execute(text("INSERT INTO units VALUES ('sw.u01','sw',1,'Greetings',NULL,NULL)"))
        conn.execute(text("INSERT INTO lessons VALUES ('sw.u01.l01','sw.u01',1,'Hello',4)"))
        conn.execute(
            text(
                "INSERT INTO items (id, lesson_id, position, type, prompt, answer, content_hash) "
                "VALUES ('sw.u01.l01.i01','sw.u01.l01',1,'choose_meaning','{}','{}','h')"
            )
        )
        guest = conn.execute(text("INSERT INTO guests DEFAULT VALUES RETURNING id")).scalar_one()
        conn.execute(
            text(
                "INSERT INTO attempts (guest_id, item_id, item_revision, context, answer, verdict)"
                " VALUES (:g, 'sw.u01.l01.i01', 1, 'lesson', '{}', 'correct')"
            ),
            {"g": guest},
        )
    for stmt in (
        "UPDATE attempts SET verdict = 'incorrect'",
        "UPDATE attempts SET idempotency_key = gen_random_uuid()",  # the replay key is immutable
        "DELETE FROM attempts",
        "TRUNCATE attempts CASCADE",
    ):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as conn:
            conn.execute(text(stmt))


def test_one_role_row_per_user_and_role(migrated: tuple[str, Engine]) -> None:
    _, engine = migrated
    with engine.begin() as conn:
        uid = conn.execute(text("INSERT INTO users DEFAULT VALUES RETURNING id")).scalar_one()
        conn.execute(
            text("INSERT INTO user_roles (user_id, role) VALUES (:u, 'admin')"), {"u": uid}
        )
    with pytest.raises(DBAPIError, match="duplicate key"), engine.begin() as conn:
        conn.execute(
            text("INSERT INTO user_roles (user_id, role) VALUES (:u, 'admin')"), {"u": uid}
        )


def test_downgrade_to_base_and_back() -> None:
    with scratch_database("tamka_test_roundtrip") as url:
        cfg = alembic_config(url)
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "base")
        engine = create_engine(url)
        with engine.connect() as conn:
            assert set(inspect(conn).get_table_names()) == {"alembic_version"}
            types = conn.execute(text("SELECT typname FROM pg_type WHERE typtype = 'e'")).all()
            assert types == []
        engine.dispose()
        command.upgrade(cfg, "head")


def test_reviewer_clips_are_pinned_to_the_revision_they_were_recorded_for() -> None:
    """Migration 0014_clip_revision (after 0014_idempotency) backfills
    `audio_assets.item_revision` for reviewer clips from `item_revisions.created_at`: a clip
    recorded before the item's latest revision is stale."""
    with scratch_database("tamka_test_clip_pin") as url:
        cfg = alembic_config(url)
        command.upgrade(cfg, "0013")
        engine = create_engine(url)
        with engine.begin() as conn:
            for stmt in (
                "INSERT INTO languages VALUES ('sw','Kiswahili','core','lang-swahili')",
                "INSERT INTO units VALUES ('sw.u01','sw',1,'Greetings',NULL,NULL)",
                "INSERT INTO lessons VALUES ('sw.u01.l01','sw.u01',1,'Hello',4)",
                "INSERT INTO items (id, lesson_id, position, type, prompt, answer, content_hash,"
                " revision) VALUES ('sw.u01.l01.i01','sw.u01.l01',1,'choose_meaning','{}','{}',"
                "'h2',2)",
                "INSERT INTO item_revisions (item_id, revision, type, prompt, answer, lexeme_ids,"
                " content_hash, created_at) VALUES"
                " ('sw.u01.l01.i01',1,'choose_meaning','{}','{}','{}','h1','2026-01-01'),"
                " ('sw.u01.l01.i01',2,'choose_meaning','{}','{}','{}','h2','2026-02-01')",
            ):
                conn.execute(text(stmt))
            users = [
                conn.execute(
                    text("INSERT INTO users (email) VALUES (:e) RETURNING id"), {"e": e}
                ).scalar_one()
                for e in ("early@example.com", "late@example.com")
            ]
            for user, when, key in ((users[0], "2026-01-15", "a"), (users[1], "2026-03-01", "b")):
                conn.execute(
                    text(
                        "INSERT INTO audio_assets (item_id, source, storage_key, sha256,"
                        " recorded_by, created_at) VALUES ('sw.u01.l01.i01', 'native', :k, :k,"
                        " :u, :t)"
                    ),
                    {"k": key, "u": user, "t": when},
                )
            conn.execute(
                text(
                    "INSERT INTO audio_assets (item_id, source, storage_key, sha256) VALUES"
                    " ('sw.u01.l01.i01', 'synthetic', 'c', 'c')"
                )
            )
        engine.dispose()
        command.upgrade(cfg, "head")
        engine = create_engine(url)
        with engine.begin() as conn:
            pins: dict[str, int | None] = dict(
                conn.execute(text("SELECT storage_key, item_revision FROM audio_assets")).all()
            )
            assert pins == {"a": 1, "b": 2, "c": None}  # TTS clips are never pinned
            conn.execute(
                text("INSERT INTO voice_events (user_id, kind) VALUES (:u, 'recording_confirmed')"),
                {"u": users[0]},
            )
        engine.dispose()
        command.downgrade(cfg, "0013")  # the audit row stays (append-only)
        command.upgrade(cfg, "head")


def _triggers(engine: Engine) -> set[tuple[str, str]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT c.relname, t.tgname FROM pg_trigger t "
                "JOIN pg_class c ON c.oid = t.tgrelid WHERE NOT t.tgisinternal"
            )
        )
        return {(r[0], r[1]) for r in rows}


def _columns(engine: Engine) -> dict[str, dict[str, bool]]:
    insp = inspect(engine)
    return {
        t: {c["name"]: bool(c["nullable"]) for c in insp.get_columns(t)}
        for t in insp.get_table_names()
        if t != "alembic_version"
    }


def test_reference_schema_sql_matches_migrations(migrated: tuple[str, Engine]) -> None:
    """db/schema.sql (the documented reference) and the migrations must describe the same tables."""
    _, migrated_engine = migrated
    ddl = (API_DIR.parent.parent / "db" / "schema.sql").read_text(encoding="utf-8")
    with scratch_database("tamka_test_reference_sql") as url:
        engine = create_engine(url)
        with engine.begin() as conn:
            conn.connection.driver_connection.execute(ddl)  # type: ignore[union-attr]
        reference = _columns(engine)
        reference_triggers = _triggers(engine)
        engine.dispose()
    assert reference == _columns(migrated_engine)
    assert reference_triggers == _triggers(migrated_engine)


def test_p2_retires_existing_synthetic_clips_and_drops_unapproved_drafts_on_downgrade() -> None:
    """Migration 0016_p2_audio: synthetic clips made before P2 (MMS-TTS) are `retired` (owner
    2026-11-24: Kiswahili is native-only; MMS is non-commercial), so an item whose only clip was
    one of them is `missing` again. A downgrade deletes drafts nobody approved (they would be
    served again without the listen status) and keeps the rest."""
    with scratch_database("tamka_test_p2_audio") as url:
        cfg = alembic_config(url)
        command.upgrade(cfg, "0014_clip_revision")
        engine = create_engine(url)
        with engine.begin() as conn:
            for stmt in (
                "INSERT INTO languages VALUES ('sw','Kiswahili','core','lang-swahili')",
                "INSERT INTO units VALUES ('sw.u01','sw',1,'Greetings',NULL,NULL)",
                "INSERT INTO lessons VALUES ('sw.u01.l01','sw.u01',1,'Hello',4)",
                "INSERT INTO items (id, lesson_id, position, type, prompt, answer, content_hash,"
                " audio_status) VALUES ('sw.u01.l01.i01','sw.u01.l01',1,'listen_type','{}','{}',"
                "'h','ready')",
                "INSERT INTO audio_assets (item_id, source, storage_key, sha256) VALUES"
                " ('sw.u01.l01.i01', 'synthetic', 'mms', 'mms')",
            ):
                conn.execute(text(stmt))
        engine.dispose()
        command.upgrade(cfg, "head")
        engine = create_engine(url)
        with engine.begin() as conn:
            status = conn.execute(text("SELECT listen_status FROM audio_assets")).scalar_one()
            assert status == "retired"
            audio = conn.execute(text("SELECT audio_status FROM items")).scalar_one()
            assert audio == "missing"
            conn.execute(
                text(
                    "INSERT INTO audio_assets (item_id, source, storage_key, sha256,"
                    " listen_status) VALUES ('sw.u01.l01.i01', 'synthetic', 'draft', 'd',"
                    " 'pending')"
                )
            )
        with (
            pytest.raises(DBAPIError, match="audio_assets_listen_status_check"),
            engine.begin() as conn,
        ):
            conn.execute(
                text(
                    "INSERT INTO audio_assets (item_id, source, storage_key, sha256)"
                    " VALUES ('sw.u01.l01.i01', 'synthetic', 'x', 'x')"
                )
            )
        engine.dispose()
        command.downgrade(cfg, "0014_clip_revision")
        engine = create_engine(url)
        with engine.connect() as conn:
            keys = conn.execute(text("SELECT storage_key FROM audio_assets")).scalars().all()
            assert keys == ["mms"]
        engine.dispose()
        command.upgrade(cfg, "head")


def test_0023_backfills_each_courses_goal_history() -> None:
    """C-01 (A14): every enrolment gets one `enrolment_goals` row, its current goal from the day
    it was created; a downgrade drops the table (and the other 0023 additions) again."""
    with scratch_database("tamka_test_goal_history") as url:
        cfg = alembic_config(url)
        command.upgrade(cfg, "0022_observability")
        engine = create_engine(url)
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO languages VALUES ('sw','Kiswahili','core','lang-swahili')")
            )
            guest = conn.execute(
                text("INSERT INTO guests DEFAULT VALUES RETURNING id")
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO enrolments (guest_id, lang, daily_min, created_at)"
                    " VALUES (:g, 'sw', 15, '2026-11-02 23:30+00')"
                ),
                {"g": guest},
            )
        engine.dispose()
        command.upgrade(cfg, "head")
        engine = create_engine(url)
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT effective_on::text, daily_min FROM enrolment_goals")
            ).all()
            assert [tuple(r) for r in rows] == [("2026-11-02", 15)]
            area = conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns"
                    " WHERE table_name = 'reviewer_languages' AND column_name = 'area'"
                )
            ).scalar_one()
            assert area == 1
        engine.dispose()
        command.downgrade(cfg, "0022_observability")
        engine = create_engine(url)
        with engine.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            assert "enrolment_goals" not in tables and "ops_heartbeats" not in tables
        engine.dispose()
