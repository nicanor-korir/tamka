"""M1-04: `GET /v1/lexicon` — accent-insensitive lemma and gloss search.

Rows are real strings from content/lexicon/*.jsonl. Trust values are varied here only to test
filtering; they say nothing about the real review state of those entries.
"""

import unicodedata
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from tamka.core.db import get_session
from tamka.core.settings import Settings, get_settings
from tamka.main import create_app
from tamka.models import AudioAsset, AudioSource, Language, Lexeme, TrustStatus
from tamka.storage import InMemoryObjectStore, get_object_store
from tamka.text import fold, nfc
from tests.dbutil import alembic_config, scratch_database

pytestmark = pytest.mark.usefixtures("require_db")

V, P, R = TrustStatus.verified, TrustStatus.pending_review, TrustStatus.rejected

# (id, lang, text, gloss_en, pos, trust)
LEXEMES = [
    ("sw.asante", "sw", "Asante", "thank you", "interjection", V),
    ("sw.asante_sana", "sw", "Asante sana", "thank you very much", "phrase", V),
    ("sw.habari", "sw", "Habari", "news; hello (greeting)", "interjection", V),
    ("ki.ni_wega", "ki", "Nĩ wega", "thank you", "phrase", V),
    ("ki.wi_mwega", "ki", "Wĩ mwega?", "Are you well? (everyday greeting)", "phrase", V),
    ("ki.tigwo_na_wega", "ki", "Tigwo na wega", "goodbye (said to people who are staying)",
     "phrase", P),
    ("ki.uhoro_waku", "ki", "Ũhoro waku?", "How are you? (lit. your news?)", "phrase", R),
    ("kln-nandi.chamgei", "kln-nandi", "Chamgei", "hello", "interjection", V),
    ("kln-nandi.kongoi", "kln-nandi", "Kongoi", "thank you", "interjection", V),
]  # fmt: skip


# Signatures for the current revision (tags as the loader and the trust loop write them).
SIGNED = {
    "sw.asante_sana": ["owner", "user:0b6c7c1e-0000-4000-8000-000000000001", "owner"],
    "ki.tigwo_na_wega": ["owner"],  # pending: a signature alone doesn't make it "checked"
}


@pytest.fixture(scope="module")
def session_factory() -> Iterator[sessionmaker[Session]]:
    with scratch_database("tamka_test_lexicon") as url:
        command.upgrade(alembic_config(url), "head")
        engine = create_engine(url)
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        with factory.begin() as s:
            s.add_all(
                [
                    Language(code="sw", name="Kiswahili", color_token="lang-swahili"),
                    Language(code="ki", name="Gĩkũyũ", color_token="lang-kikuyu"),
                    Language(code="kln-nandi", name="Nandi", color_token="lang-nandi"),
                    Language(code="sheng", name="Sheng", color_token="lang-sheng"),
                ]
            )
            s.flush()
            for lid, lang, text, gloss, pos, trust in LEXEMES:
                t = nfc(text)
                s.add(
                    Lexeme(
                        id=lid, lang=lang, text=t, text_folded=fold(t), gloss_en=gloss, pos=pos,
                        dialect="nandi" if lang == "kln-nandi" else "standard",
                        register="neutral", trust=trust, content_hash=f"test-{lid}",
                        reviewed_by=SIGNED.get(lid, []),
                    )
                )  # fmt: skip
        yield factory
        engine.dispose()


STORE = InMemoryObjectStore()


def _client(factory: sessionmaker[Session], *, serve_pending: bool = False) -> TestClient:
    app: FastAPI = create_app()

    def session() -> Iterator[Session]:
        with factory() as s:
            yield s

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_settings] = lambda: Settings(serve_pending_content=serve_pending)
    app.dependency_overrides[get_object_store] = lambda: STORE
    return TestClient(app)


@pytest.fixture(scope="module")
def client(session_factory: sessionmaker[Session]) -> TestClient:
    return _client(session_factory)


def _search(client: TestClient, **params: object) -> list[dict[str, object]]:
    res = client.get("/v1/lexicon", params=params)
    assert res.status_code == 200, res.text
    items: list[dict[str, object]] = res.json()["items"]
    return items


def _texts(items: list[dict[str, object]]) -> list[object]:
    return [i["text"] for i in items]


def test_wega_finds_ni_wega(client: TestClient) -> None:
    assert "Nĩ wega" in _texts(_search(client, q="wega"))


@pytest.mark.parametrize("q", ["wega", "WEGA", "Wega", "nĩ wega", "NĨ WEGA", "ni wega"])
def test_accent_and_case_insensitive(client: TestClient, q: str) -> None:
    assert "Nĩ wega" in _texts(_search(client, q=q))


def test_nfd_query_matches(client: TestClient) -> None:
    nfd = unicodedata.normalize("NFD", "Nĩ wega")
    assert nfd != "Nĩ wega"
    items = _search(client, q=nfd)
    assert items[0]["text"] == "Nĩ wega"
    # Stored display text is NFC and keeps its tilde.
    assert items[0]["text"] == unicodedata.normalize("NFC", "Nĩ wega")


def test_query_with_diacritic_prefix(client: TestClient) -> None:
    assert "Nĩ wega" in _texts(_search(client, q="nĩ"))


def test_thank_finds_sw_ki_and_nandi(client: TestClient) -> None:
    items = _search(client, q="thank")
    langs = {i["lang"] for i in items}
    assert {"sw", "ki", "kln-nandi"} <= langs
    assert {"Asante", "Asante sana", "Nĩ wega", "Kongoi"} <= set(_texts(items))


def test_exact_gloss_ranks_before_partial(client: TestClient) -> None:
    texts = _texts(_search(client, q="thank you"))
    assert texts.index("Asante") < texts.index("Asante sana")
    assert texts.index("Nĩ wega") < texts.index("Asante sana")


def test_small_typo_still_matches(client: TestClient) -> None:
    assert "Asante" in _texts(_search(client, q="asanti"))


def test_lang_filter(client: TestClient) -> None:
    items = _search(client, q="thank", lang="ki")
    assert items and {i["lang"] for i in items} == {"ki"}


def test_unknown_lang_is_404(client: TestClient) -> None:
    res = client.get("/v1/lexicon", params={"lang": "xx"})
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "language_not_found"


def test_entry_shape(client: TestClient) -> None:
    [entry] = [i for i in _search(client, q="asante", lang="sw") if i["id"] == "sw.asante"]
    assert entry == {
        "id": "sw.asante", "lang": "sw", "text": "Asante", "gloss_en": "thank you",
        "dialect": "standard", "register": "neutral", "trust": "verified",
        "pos": "interjection",
        "tags": [],  # the default dialect and register say nothing; pos is its own field
        "checked_by": None,  # verified, but no signature recorded
        "origin": "unknown",  # the test row has no sources
        "example": None,  # no lesson items in this database
    }  # fmt: skip


def test_non_default_dialect_is_a_tag(client: TestClient) -> None:
    [kongoi] = [i for i in _search(client, q="kongoi") if i["id"] == "kln-nandi.kongoi"]
    assert kongoi["tags"] == ["nandi"]


def test_checked_by_counts_distinct_signers_of_verified_words(
    session_factory: sessionmaker[Session],
) -> None:
    dev = _client(session_factory, serve_pending=True)
    items = {i["id"]: i for i in _search(dev, verified="false", limit=100)}
    assert items["sw.asante_sana"]["checked_by"] == {
        "count": 2,
        "lang": "sw",
        "lang_name": "Kiswahili",
    }
    assert items["ki.tigwo_na_wega"]["checked_by"] is None
    assert "user:" not in str(items["sw.asante_sana"])  # counts only, never who


def test_total_counts_every_page(client: TestClient) -> None:
    full = [i["id"] for i in _search(client, q="thank", limit=100)]
    for params in ({"q": "thank", "limit": 1}, {"q": "thank", "limit": 100}):
        assert client.get("/v1/lexicon", params=params).json()["total"] == len(full)
    first = client.get("/v1/lexicon", params={"limit": 2}).json()
    assert first["total"] == 7
    second = client.get("/v1/lexicon", params={"limit": 2, "cursor": first["next_cursor"]})
    assert second.json()["total"] == 7
    assert client.get("/v1/lexicon", params={"lang": "ki"}).json()["total"] == 2


def test_words_by_lang_marks_languages_without_a_lexicon(
    session_factory: sessionmaker[Session], client: TestClient
) -> None:
    body = client.get("/v1/lexicon", params={"q": "zzzz", "lang": "sw"}).json()
    assert body["total"] == 0
    assert body["words_by_lang"] == {"sw": 3, "ki": 2, "kln-nandi": 2, "sheng": 0}
    dev = _client(session_factory, serve_pending=True)
    assert dev.get("/v1/lexicon", params={"verified": "false"}).json()["words_by_lang"]["ki"] == 3


def test_pending_hidden_by_default(client: TestClient) -> None:
    assert "Tigwo na wega" not in _texts(_search(client, q="wega"))
    # verified=false without SERVE_PENDING_CONTENT still serves verified only (rule 1).
    items = _search(client, q="wega", verified="false")
    assert "Tigwo na wega" not in _texts(items)
    assert {i["trust"] for i in items} == {"verified"}


def test_pending_served_when_flag_on(session_factory: sessionmaker[Session]) -> None:
    dev = _client(session_factory, serve_pending=True)
    assert "Tigwo na wega" in _texts(_search(dev, q="wega", verified="false"))
    # The default (verified=true) stays verified-only even in dev.
    assert "Tigwo na wega" not in _texts(_search(dev, q="wega"))


def test_rejected_never_returned(session_factory: sessionmaker[Session]) -> None:
    dev = _client(session_factory, serve_pending=True)
    for c in (dev, _client(session_factory)):
        for verified in ("true", "false"):
            assert "ki.uhoro_waku" not in {
                i["id"] for i in _search(c, q="uhoro", verified=verified)
            }
            everything = _search(c, verified=verified, limit=100)
            assert "ki.uhoro_waku" not in {i["id"] for i in everything}


def _walk(client: TestClient, **params: object) -> list[str]:
    ids: list[str] = []
    cursor: str | None = None
    for _ in range(20):
        query = dict(params) | ({"cursor": cursor} if cursor else {})
        res = client.get("/v1/lexicon", params=query)
        assert res.status_code == 200, res.text
        body = res.json()
        ids += [i["id"] for i in body["items"]]
        cursor = body["next_cursor"]
        if cursor is None:
            return ids
    raise AssertionError("pagination did not terminate")


def test_browse_order_and_keyset_pagination(client: TestClient) -> None:
    full = [i["id"] for i in _search(client, limit=100)]
    assert full == [
        "ki.ni_wega", "ki.wi_mwega", "kln-nandi.chamgei", "kln-nandi.kongoi", "sw.asante",
        "sw.asante_sana", "sw.habari",
    ]  # fmt: skip
    assert _walk(client, limit=2) == full


def test_search_pagination(client: TestClient) -> None:
    full = [i["id"] for i in _search(client, q="thank", limit=100)]
    assert len(full) >= 3
    assert _walk(client, q="thank", limit=1) == full


def test_last_page_has_null_cursor(client: TestClient) -> None:
    res = client.get("/v1/lexicon", params={"limit": 100})
    assert res.json()["next_cursor"] is None


def test_bad_cursor_is_400(client: TestClient) -> None:
    res = client.get("/v1/lexicon", params={"cursor": "not-a-cursor!"})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "invalid_cursor"


@pytest.mark.parametrize("limit", [0, 101, "abc"])
def test_limit_validation_envelope(client: TestClient, limit: object) -> None:
    res = client.get("/v1/lexicon", params={"limit": limit})
    assert res.status_code == 400
    err = res.json()["error"]
    assert err["code"] == "validation_error"
    assert "limit" in err["message"]
    assert err["request_id"] == res.headers["X-Request-ID"]


def test_like_wildcards_are_literal(client: TestClient) -> None:
    assert _search(client, q="%") == []
    assert _search(client, q="_") == []


def test_audio_url_is_signed_native_first(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    with session_factory.begin() as s:
        s.add_all(
            [
                AudioAsset(lexeme_id="sw.asante", source=AudioSource.synthetic,
                           listen_status="approved",
                           storage_key="audio/sw/sw.asante/synthetic-a.opus", sha256="a"),
                AudioAsset(lexeme_id="ki.ni_wega", source=AudioSource.synthetic,
                           listen_status="approved",
                           storage_key="audio/ki/ki.ni_wega/synthetic-b.opus", sha256="b"),
                AudioAsset(lexeme_id="ki.ni_wega", source=AudioSource.native,
                           storage_key="audio/ki/ki.ni_wega/native-c.opus", sha256="c"),
            ]
        )  # fmt: skip
    try:
        by_id = {i["id"]: i for i in _search(client, q="thank")}
        assert by_id["sw.asante"]["audio_source"] == "synthetic"
        assert by_id["sw.asante"]["audio_url"] == STORE.presigned_get_url(
            "audio/sw/sw.asante/synthetic-a.opus"
        )
        assert by_id["ki.ni_wega"]["audio_source"] == "native"
        chamgei = _search(client, q="chamgei")[0]
        assert "audio_url" not in chamgei and "audio_source" not in chamgei
    finally:
        with session_factory.begin() as s:
            s.execute(delete(AudioAsset))
