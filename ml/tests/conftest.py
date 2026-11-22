"""Shared fixtures: a migrated throwaway Postgres database seeded with a tiny course."""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import tamka
from tamka.core.settings import get_settings
from tamka.models import (
    ExerciseType,
    Item,
    ItemLexeme,
    Language,
    Lesson,
    Lexeme,
    TrustStatus,
    Unit,
)
from tamka.text import fold
from tamka_ml.tts.encode import EncodedAudio, check_encoded

API_DIR = Path(tamka.__file__).resolve().parents[1]
SCRATCH_DB = "tamka_test_ml_audio"


def _admin_url() -> str:
    return make_url(get_settings().database_url).set(database="postgres").render_as_string(False)


@pytest.fixture(scope="session")
def migrated_url() -> Iterator[str]:
    """Create and migrate a scratch database once per session. In CI a missing db fails."""
    admin = create_engine(_admin_url(), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{SCRATCH_DB}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{SCRATCH_DB}"'))
    except SQLAlchemyError:
        admin.dispose()
        if os.environ.get("CI"):
            pytest.fail("DATABASE_URL is unreachable in CI")
        pytest.skip("Postgres not reachable; run `docker compose up -d db`")
    url = make_url(get_settings().database_url).set(database=SCRATCH_DB)
    url_s = url.render_as_string(hide_password=False)
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url_s)
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    try:
        yield url_s
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{SCRATCH_DB}" WITH (FORCE)'))
        admin.dispose()


def _lexeme(id_: str, lang: str, text_: str, gloss: str) -> Lexeme:
    return Lexeme(
        id=id_,
        lang=lang,
        text=text_,
        text_folded=fold(text_),
        gloss_en=gloss,
        trust=TrustStatus.verified,
        content_hash="h",
    )


def _item(
    id_: str,
    lesson: str,
    pos: int,
    type_: ExerciseType,
    prompt: dict[str, object],
    answer: dict[str, object],
    trust: TrustStatus = TrustStatus.verified,
) -> Item:
    return Item(
        id=id_,
        lesson_id=lesson,
        position=pos,
        type=type_,
        prompt=prompt,
        answer=answer,
        trust=trust,
        content_hash="h",
        audio_status="missing" if prompt.get("audio") else "not_needed",
    )


def seed(session: Session) -> None:
    """A miniature course using the seed content's own (owner-verified) phrases."""
    cm, ct, lt = ExerciseType.choose_meaning, ExerciseType.choose_target, ExerciseType.listen_type
    session.add_all(
        [
            Language(code="sw", name="Kiswahili", color_token="lang-swahili"),
            Language(code="ki", name="Gĩkũyũ", color_token="lang-kikuyu"),
            Language(code="kln-nandi", name="Nandi", status="beta", color_token="lang-nandi"),
        ]
    )
    session.flush()
    for lang in ("sw", "ki", "kln-nandi"):
        session.add(Unit(id=f"{lang}.u01", lang=lang, position=1, title="Greetings"))
    session.flush()
    for lang in ("sw", "ki", "kln-nandi"):
        session.add(Lesson(id=f"{lang}.u01.l01", unit_id=f"{lang}.u01", position=1, title="Hi"))
    session.add_all(
        [
            _lexeme("ki.wi_mwega", "ki", "Wĩ mwega?", "Are you well?"),
            _lexeme("ki.ni_wega", "ki", "Nĩ wega", "thank you"),
            _lexeme("sw.habari", "sw", "Habari", "news; hello"),
            _lexeme("kln-nandi.chamgei", "kln-nandi", "Chamgei", "hello"),
        ]
    )
    session.flush()
    session.add_all(
        [
            _item("ki.u01.l01.i01", "ki.u01.l01", 1, cm, {"text": "Wĩ mwega?", "audio": True},
                  {"options": ["Are you well?", "Thank you"], "correct": 0}),
            _item("ki.u01.l01.i02", "ki.u01.l01", 2, ct, {"text_en": "Thank you"},
                  {"options": ["Nĩ wega", "Wĩ mwega?"], "correct": 0}),
            _item("ki.u01.l01.i03", "ki.u01.l01", 3, lt, {"audio": True, "hint_en": "Thank you"},
                  {"accepted": ["Nĩ wega"], "strict_diacritics": False}),
            _item("sw.u01.l01.i01", "sw.u01.l01", 1, cm, {"text": "Habari", "audio": True},
                  {"options": ["news; hello", "thanks"], "correct": 0}),
            _item("sw.u01.l01.i02", "sw.u01.l01", 2, cm, {"text": "Habari", "audio": True},
                  {"options": ["news; hello", "thanks"], "correct": 0},
                  trust=TrustStatus.rejected),
            _item("kln-nandi.u01.l01.i01", "kln-nandi.u01.l01", 1, cm,
                  {"text": "Chamgei", "audio": True}, {"options": ["hello", "bye"], "correct": 0}),
        ]
    )  # fmt: skip
    session.flush()
    session.add_all(
        [
            ItemLexeme(item_id="ki.u01.l01.i01", lexeme_id="ki.wi_mwega"),
            ItemLexeme(item_id="ki.u01.l01.i02", lexeme_id="ki.ni_wega"),
            ItemLexeme(item_id="ki.u01.l01.i03", lexeme_id="ki.ni_wega"),
            ItemLexeme(item_id="sw.u01.l01.i01", lexeme_id="sw.habari"),
            ItemLexeme(item_id="kln-nandi.u01.l01.i01", lexeme_id="kln-nandi.chamgei"),
        ]
    )
    session.flush()


@pytest.fixture
def db(migrated_url: str) -> Iterator[Session]:
    """A seeded session, rolled back after each test."""
    engine = create_engine(migrated_url)
    with engine.connect() as conn:
        trans = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint")
        seed(session)
        try:
            yield session
        finally:
            session.close()
            trans.rollback()
    engine.dispose()


def fake_ogg(payload: bytes) -> bytes:
    """Bytes that pass `check_encoded`: an Ogg page with an OpusHead and a granule position."""
    head = b"OpusHead" + bytes([1, 1]) + (312).to_bytes(2, "little") + b"\0" * 8
    granule = (312 + 48_000).to_bytes(8, "little", signed=True)  # one second of audio
    return b"OggS\0\0" + b"\0" * 8 + head + b"OggS\0\0" + granule + payload


def fake_encoder(path: Path) -> EncodedAudio:
    """Deterministic stand-in for ffmpeg: the 'opus' is the file content wrapped in Ogg."""
    return check_encoded(fake_ogg(path.read_bytes()), label=path.name)
