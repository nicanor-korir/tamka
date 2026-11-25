"""R-10: word review. The word queue by topic and source, in a chosen order, a page at a time,
with what the fast review card shows (topic, source, an AI candidate's confidence and batch, a
Hollis word's short form and variants); decisions keep the usual per-word rules; and a decision
made in /reviewer wins over the owner verification file.

Placeholder strings in brackets are test data, not language content.
"""

import json
import os
import re
import unicodedata
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select, update
from sqlalchemy.orm import Session

from tamka.admin.__main__ import grant
from tamka.auth.session import Learner, encode_session
from tamka.content.load import load_content
from tamka.content.meta import (
    TOPICS,
    SourceForms,
    parse_source_forms,
    parse_topics,
    topic_of,
    word_topics,
)
from tamka.core.settings import Settings
from tamka.models import Lexeme, ReviewTask, TrustStatus, User
from tamka.storage import InMemoryObjectStore
from tamka.trust.lexemes import open_lexeme_task
from tamka.trust.words import WordRow, WordSource, word_page, word_source
from tests.dbutil import FIXTURE_CONTENT, LIVE_CONTENT, loaded_template, scratch_database
from tests.test_lessons_api import SECRET, make_client
from tests.test_lexeme_review import copy_content, decide, lexicon_lines

# ───────────── content facts (no database) ─────────────

TOPICS_FILE = """# A comment, then the format `tamka_ml.units topics` writes (owner-editable).
lang: sw
words:
  sw.a: food  # "x" · pending_review · gloss keyword "x"
  sw.b: null  # kept out of every unit
  sw.c: "market"
  sw.d: ~
  sw.e: not a topic
  sw.f:

other:
  sw.g: food
"""


def test_the_topics_file_reader() -> None:
    assert parse_topics(TOPICS_FILE) == {
        "sw.a": "food",
        "sw.b": None,
        "sw.c": "market",
        "sw.d": None,
        "sw.f": None,
    }


def test_the_live_topics_files_read_as_yaml_reads_them() -> None:
    """The small reader agrees with a YAML parser on the real files (the unit builder's view)."""
    yaml: Any = pytest.importorskip("yaml")
    paths = sorted((LIVE_CONTENT / "topics").glob("*.yaml"))
    assert paths
    for path in paths:
        text = path.read_text("utf-8")
        words = yaml.safe_load(text).get("words") or {}
        expected = {str(k): None if v in (None, "", "none") else str(v) for k, v in words.items()}
        assert parse_topics(text) == expected, path.name


def test_topics_are_the_units_in_order() -> None:
    """TOPICS (the word review's topic order) = ml/configs/units.v1.yaml → outline."""
    config = LIVE_CONTENT.parent / "ml" / "configs" / "units.v1.yaml"
    if not config.is_file():
        pytest.skip("no ml config in this checkout")
    outline = config.read_text("utf-8").split("\noutline:\n", 1)[1]
    keys: list[str] = []
    for line in outline.splitlines():
        if line.strip() and not line.startswith(" "):
            break
        if m := re.match(r"^  ([a-z_]+):\s*$", line):
            keys.append(m.group(1))
    assert tuple(keys) == TOPICS


def test_word_topics_follow_the_file_and_refuse_odd_languages(tmp_path: Path) -> None:
    assert word_topics(tmp_path, "sw") == {}  # no file: no topics
    path = tmp_path / "topics" / "sw.yaml"
    path.parent.mkdir()
    path.write_text("words:\n  sw.a: food\n", "utf-8")
    assert word_topics(tmp_path, "sw") == {"sw.a": "food"}
    path.write_text("words:\n  sw.a: market\n", "utf-8")
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    assert word_topics(tmp_path, "sw") == {"sw.a": "market"}  # re-read once it changed
    assert word_topics(tmp_path, "../sw") == {}


def test_source_forms_come_from_the_lexicon_lines() -> None:
    nfd = unicodedata.normalize("NFD", "[shórt]")
    lines = [
        {"id": "x.a", "form_short": nfd, "variants": ["[v1]", "[v2]"]},
        {"id": "x.b", "text": "[no forms]"},
        {"id": "x.c", "variants": []},
    ]
    text = "\n".join(json.dumps(r, ensure_ascii=False) for r in lines) + "\nnot json\n"
    forms = parse_source_forms(text)
    assert forms == {"x.a": SourceForms(unicodedata.normalize("NFC", "[shórt]"), ("[v1]", "[v2]"))}


def test_a_words_topic_is_its_line_then_its_candidate_batch() -> None:
    topics: dict[str, str | None] = {"sw.a": "food", "sw.b": None}
    assert topic_of("sw.a", {"topic": "market"}, topics) == "food"
    assert topic_of("sw.b", {"topic": "market"}, topics) is None  # `null` in the file wins
    assert topic_of("sw.c", {"topic": "market"}, topics) == "market"
    assert topic_of("sw.c", {"topic": "[not a topic]"}, topics) is None
    assert topic_of("sw.c", {}, topics) is None


def test_one_source_per_word() -> None:
    assert word_source(["ai-candidate"], None) == "ai-candidate"
    assert word_source(["hollis1909"], None) == "hollis1909"
    assert word_source(["contributor"], None) == "suggested"
    assert word_source(["owner"], uuid.uuid4()) == "suggested"  # suggested in the app
    assert word_source(["owner"], None) == "owner"
    assert word_source(["seed-kit"], None) == "seed-kit"
    assert word_source([], None) == "other"


T0 = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)


def _row(
    n: int, text: str, topic: str | None, source: WordSource = "ai-candidate", priority: int = 0
) -> WordRow:
    return WordRow(
        task_id=uuid.UUID(int=n),
        priority=priority,
        created_at=T0 + timedelta(minutes=n),
        lang="sw",
        lexeme_id=f"sw.w{n}",
        text=text,
        topic=topic,
        source=source,
    )


ROWS = [
    _row(1, "[zeta]", "food"),
    _row(2, "[Ábaco]", "food"),
    _row(3, "[beta]", "greetings", "hollis1909"),
    _row(4, "[alpha]", None),
    _row(5, "[gamma]", "food", "hollis1909", priority=10),
    _row(6, "[delta]", "custom_topic"),
]
TEXT = {r.task_id: r.text for r in ROWS}


def _texts(ids: list[uuid.UUID]) -> list[str]:
    return [TEXT[i] for i in ids]


def _facets(facets: Any) -> list[tuple[str, int]]:
    return [(f.value, f.count) for f in facets]


def test_word_page_orders_filters_counts_and_pages() -> None:
    page = word_page(ROWS, topic=None, source=None, sort="topic", offset=0, limit=10)
    # Unit order (greetings is unit 1, food unit 5), then any other topic, then no topic; A to Z
    # within a topic, accents ignored ("[Ábaco]" sorts as "[abaco]").
    order = ["[beta]", "[Ábaco]", "[gamma]", "[zeta]", "[delta]", "[alpha]"]
    assert _texts(page.task_ids) == order
    assert page.total == 6
    assert _facets(page.topics) == [("greetings", 1), ("food", 3), ("custom_topic", 1), ("none", 1)]
    assert _facets(page.sources) == [("ai-candidate", 4), ("hollis1909", 2)]

    # Each facet counts under the other filter.
    food = word_page(ROWS, topic="food", source=None, sort="topic", offset=0, limit=10)
    assert (_texts(food.task_ids), food.total) == (["[Ábaco]", "[gamma]", "[zeta]"], 3)
    assert _facets(food.sources) == [("ai-candidate", 2), ("hollis1909", 1)]
    assert _facets(food.topics) == _facets(page.topics)
    hollis = word_page(ROWS, topic=None, source="hollis1909", sort="topic", offset=0, limit=10)
    assert _texts(hollis.task_ids) == ["[beta]", "[gamma]"]
    assert _facets(hollis.topics) == [("greetings", 1), ("food", 1)]
    none = word_page(ROWS, topic="none", source=None, sort="topic", offset=0, limit=10)
    assert _texts(none.task_ids) == ["[alpha]"]

    oldest = word_page(ROWS, topic=None, source=None, sort="oldest", offset=0, limit=10)
    assert oldest.task_ids == [r.task_id for r in ROWS]
    first = word_page(ROWS, topic=None, source=None, sort="priority", offset=0, limit=10)
    assert _texts(first.task_ids)[0] == "[gamma]"  # priority first, then oldest

    # Pages: every word is reachable, and each page says the total.
    p1 = word_page(ROWS, topic=None, source=None, sort="topic", offset=0, limit=4)
    p2 = word_page(ROWS, topic=None, source=None, sort="topic", offset=4, limit=4)
    assert _texts(p1.task_ids + p2.task_ids) == order
    assert (len(p2.task_ids), p1.total, p2.total) == (2, 6, 6)


# ───────────── database ─────────────

db_only = pytest.mark.usefixtures("require_db")
RUN_ID = "2026-11-24T1200Z-r10test"
VIA = "content/verify/kln-nandi-words.yaml"


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_wordrev_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_wordrev", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def candidate(n: int, text: str, topic: str, confidence: float, **prov: Any) -> dict[str, Any]:
    return {
        "id": f"sw.r10_{n}",
        "lang": "sw",
        "text": text,
        "gloss_en": f"a placeholder {n}",
        "pos": "noun",
        "dialect": "standard",
        "register": "neutral",
        "trust": "pending_review",
        "sources": ["ai-candidate"],
        "provenance": {
            "source": "ai-candidate",
            "model": "claude-haiku-5-5",
            "prompt_template_sha256": "0" * 64,
            "topic": topic,
            "run_id": RUN_ID,
            "confidence": confidence,
            "created": "2026-11-24",
            **prov,
        },
    }


def hollis(n: int, text: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": f"kln-nandi.r10_{n}",
        "lang": "kln-nandi",
        "text": text,
        "gloss_en": f"a placeholder {n}",
        "pos": "noun",
        **extra,
        "dialect": "nandi",
        "register": "neutral",
        "trust": "pending_review",
        "sources": ["hollis1909"],
    }


SW_WORDS = [
    candidate(1, "[zebu]", "food", 0.9),
    candidate(2, "[apple]", "food", 0.4),
    candidate(3, "[mango]", "food", 0.7),  # its line in the topics file says market
    candidate(4, "[hello]", "greetings", 0.8),
]
NANDI_WORDS = [
    hollis(1, "[arm]", form_short="[short]", variants=["[variant]"]),
    hollis(2, "[leg]"),
    hollis(3, "[eye]"),
    {
        **candidate(9, "[candidate]", "body", 0.5, needs_lead=True),
        "id": "kln-nandi.r10_9",
        "lang": "kln-nandi",
        "dialect": "nandi",
    },
]
TOPIC_LINES = {
    "sw": {"sw.r10_1": "food", "sw.r10_2": "food", "sw.r10_3": "market", "sw.r10_4": "greetings"},
    "kln-nandi": {"kln-nandi.r10_1": "body", "kln-nandi.r10_2": "body", "kln-nandi.r10_3": "body"},
}


def write_lexicon(root: Path, lang: str, rows: list[dict[str, Any]]) -> None:
    path = root / "lexicon" / f"{lang}.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")


def word_content(tmp_path: Path) -> Path:
    """The fixture content plus pending candidate and Hollis words, with their topic lines."""
    root = copy_content(tmp_path)
    for lang, words in (("sw", SW_WORDS), ("kln-nandi", NANDI_WORDS)):
        write_lexicon(root, lang, lexicon_lines(root, lang) + words)
        lines = "".join(f"  {wid}: {topic}\n" for wid, topic in TOPIC_LINES[lang].items())
        (root / "topics").mkdir(exist_ok=True)
        (root / "topics" / f"{lang}.yaml").write_text(f"lang: {lang}\nwords:\n{lines}", "utf-8")
    return root


def loaded(db: Session, tmp_path: Path) -> Path:
    root = word_content(tmp_path)
    load_content(db, root)
    # Distinct creation times, so "oldest first" has one answer: the file order.
    for n, row in enumerate(SW_WORDS + NANDI_WORDS):
        db.execute(
            update(ReviewTask)
            .where(ReviewTask.lexeme_id == row["id"], ReviewTask.status == "open")
            .values(created_at=T0 + timedelta(minutes=n))
        )
    db.commit()
    return root


def reviewer(
    engine: Engine, db: Session, root: Path, email: str, lang: str, *, lead: bool = False
) -> TestClient:
    code, _, dialect = lang.partition("/")
    grant(db, email, "reviewer", code, dialect or "standard", lead=lead)
    db.commit()
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    c = make_client(engine, InMemoryObjectStore(), pending=False, content_dir=root)
    c.cookies.set(
        "tamka_session", encode_session(Learner("user", user.id), Settings(session_secret=SECRET))
    )
    c.cookies.set("tamka_csrf", "csrf-token")
    c.headers["X-CSRF-Token"] = "csrf-token"
    return c


def queue(c: TestClient, **params: Any) -> Any:
    res = c.get("/v1/reviewer/queue", params=params)
    assert res.status_code == 200, res.text
    return res.json()


def titles(body: Any) -> list[str]:
    return [t["title"] for t in body["tasks"]]


@db_only
def test_the_word_queue_by_topic_and_source_a_page_at_a_time(
    engine: Engine, db: Session, tmp_path: Path
) -> None:
    root = loaded(db, tmp_path)
    r = reviewer(engine, db, root, "sw@example.com", "sw")

    body = queue(r, lang="sw", kind="lexeme", sort="topic", limit=100)
    # Greetings (unit 1), market (unit 4: the topics file moved [mango] there), food (unit 5).
    assert titles(body) == ["[hello]", "[mango]", "[apple]", "[zebu]"]
    assert (body["total"], body["offset"], body["counts"]["words"]) == (4, 0, 4)
    assert body["facets"] == {
        "topics": [
            {"value": "greetings", "count": 1},
            {"value": "market", "count": 1},
            {"value": "food", "count": 2},
        ],
        "sources": [{"value": "ai-candidate", "count": 4}],
    }
    apple = body["tasks"][2]
    assert (apple["kind"], apple["lexeme_id"], apple["subtitle_en"]) == (
        "lexeme",
        "sw.r10_2",
        "a placeholder 2",
    )
    assert apple["word"] == {
        "revision": 1,
        "pos": "noun",
        "register": "neutral",
        "dialect": "standard",
        "gloss_sw": None,
        "notes": None,
        "trust": "pending_review",
        "sources": ["ai-candidate"],
        "source": "ai-candidate",
        "topic": "food",
        "suggested": False,
        "needs_lead": False,
        "used_by": 0,
        "confidence": 0.4,
        "run_id": RUN_ID,
        "model": "claude-haiku-5-5",
        "form_short": None,
        "variants": [],
        "audio_url": None,
        "audio_source": None,
    }

    food = queue(r, lang="sw", topic="food", sort="topic")  # a topic implies words
    assert (titles(food), food["total"]) == (["[apple]", "[zebu]"], 2)
    page = queue(r, lang="sw", kind="lexeme", sort="topic", limit=1, offset=2)
    assert (titles(page), page["total"], page["offset"]) == (["[apple]"], 4, 2)
    oldest = queue(r, lang="sw", kind="lexeme", sort="oldest")
    assert titles(oldest) == ["[zebu]", "[apple]", "[mango]", "[hello]"]
    assert queue(r, lang="sw", source="hollis1909")["total"] == 0

    bad = r.get("/v1/reviewer/queue", params={"kind": "item", "topic": "food"})
    assert (bad.status_code, bad.json()["error"]["code"]) == (400, "validation_error")
    # The desk's own queue still works as before, with the counts for its links.
    desk = queue(r, lang="sw")
    assert desk["facets"] is None and desk["counts"]["words"] == 4
    assert desk["total"] == desk["counts"]["items"] + desk["counts"]["words"]


@db_only
def test_hollis_words_show_their_forms_and_keep_the_per_word_rules(
    engine: Engine, db: Session, tmp_path: Path
) -> None:
    root = loaded(db, tmp_path)
    lead = reviewer(engine, db, root, "lead@example.com", "kln-nandi/nandi", lead=True)
    one = reviewer(engine, db, root, "one@example.com", "kln-nandi/nandi")
    two = reviewer(engine, db, root, "two@example.com", "kln-nandi/nandi")

    body = queue(one, lang="kln-nandi", source="hollis1909", sort="topic")
    assert titles(body) == ["[arm]", "[eye]", "[leg]"]
    arm = body["tasks"][0]
    assert arm["origin"] == "person"
    assert arm["word"]["source"] == "hollis1909" and arm["word"]["topic"] == "body"
    assert (arm["word"]["form_short"], arm["word"]["variants"]) == ("[short]", ["[variant]"])
    assert arm["word"]["confidence"] is None and arm["word"]["run_id"] is None
    # The word's task card (the desk) shows the same facts.
    detail = one.get(f"/v1/reviewer/tasks/{arm['id']}").json()
    assert detail["task"]["word"]["form_short"] == "[short]"

    # A non-lead's approval is the first of two; the word stays pending.
    res = decide(one, arm["id"], "approve", dialect="nandi").json()
    assert (res["approvals"], res["approvals_needed"], res["item_trust"]) == (
        1,
        2,
        "pending_review",
    )
    assert res["task_status"] == "open"
    again = decide(one, arm["id"], "approve", dialect="nandi")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_decided")
    assert "[arm]" not in titles(queue(one, lang="kln-nandi", kind="lexeme"))  # decided: gone
    assert queue(lead, lang="kln-nandi", source="hollis1909")["tasks"][0]["approvals"] == 1

    # A lead's approval verifies at once.
    leg = next(t for t in body["tasks"] if t["title"] == "[leg]")
    res = decide(lead, leg["id"], "approve", dialect="nandi").json()
    assert (res["item_trust"], res["task_status"]) == ("verified", "resolved")
    word = make_client(engine, InMemoryObjectStore(), pending=False).get(
        "/v1/lexicon/kln-nandi.r10_2"
    )
    assert word.status_code == 200 and word.json()["word"]["text"] == "[leg]"
    assert "[leg]" not in titles(queue(two, lang="kln-nandi", kind="lexeme"))

    # The fast review's "Other" reason rejects a word (R-10).
    eye = next(t for t in body["tasks"] if t["title"] == "[eye]")
    res = decide(two, eye["id"], "reject", reasons=["other"])
    assert res.status_code == 200 and res.json()["item_trust"] == "rejected"

    # An AI candidate only a lead can verify: two regular approvals leave it pending.
    cand = queue(one, lang="kln-nandi", source="ai-candidate")["tasks"][0]
    assert cand["word"]["needs_lead"] is True
    decide(one, cand["id"], "approve", dialect="nandi")
    res = decide(two, cand["id"], "approve", dialect="nandi").json()
    assert (res["approvals"], res["item_trust"], res["task_status"]) == (
        2,
        "pending_review",
        "open",
    )
    res = decide(lead, cand["id"], "approve", dialect="nandi").json()
    assert res["item_trust"] == "verified"


@db_only
def test_a_suggestion_is_out_of_its_suggesters_word_queue_unless_a_lead(
    engine: Engine, db: Session, tmp_path: Path
) -> None:
    root = loaded(db, tmp_path)
    one = reviewer(engine, db, root, "one@example.com", "sw")
    two = reviewer(engine, db, root, "two@example.com", "sw")
    lead = reviewer(engine, db, root, "lead@example.com", "sw", lead=True)
    body = {"lang": "sw", "text": "[suggested]", "gloss_en": "a placeholder"}
    assert one.post("/v1/reviewer/lexemes", json=body).status_code == 201
    assert lead.post("/v1/reviewer/lexemes", json={**body, "text": "[lead's]"}).status_code == 201

    assert queue(one, lang="sw", source="suggested")["total"] == 1  # the lead's, not their own
    both = ["[lead's]", "[suggested]"]
    assert titles(queue(two, lang="sw", source="suggested", sort="topic")) == both
    mine = queue(lead, lang="sw", source="suggested", sort="topic")
    assert titles(mine) == both  # a lead's own suggestion stays in their queue
    res = decide(lead, mine["tasks"][0]["id"], "approve").json()
    assert res["item_trust"] == "verified"  # a lead may verify their own suggestion
    facets = {
        f["value"]: f["count"] for f in queue(two, lang="sw", kind="lexeme")["facets"]["sources"]
    }
    assert facets == {"ai-candidate": 4, "suggested": 1}


@db_only
def test_a_decision_made_in_the_app_wins_over_the_verification_file(
    engine: Engine, db: Session, tmp_path: Path
) -> None:
    """docs/07 → Owner verification file → Precedence: the file's decisions reach the database
    through the content load, which never lets them overturn a decision made in /reviewer, even
    before the nightly export has brought that decision into the lexicon."""
    root = loaded(db, tmp_path)
    lead = reviewer(engine, db, root, "lead@example.com", "kln-nandi/nandi", lead=True)
    tasks = {t["title"]: t for t in queue(lead, lang="kln-nandi", source="hollis1909")["tasks"]}
    assert decide(lead, tasks["[arm]"]["id"], "reject", reasons=["made_up_word"]).status_code == 200
    assert decide(lead, tasks["[leg]"]["id"], "approve", dialect="nandi").status_code == 200
    db.expire_all()
    signed = db.get(Lexeme, "kln-nandi.r10_2")
    assert signed is not None and signed.reviewed_by[0].startswith("user:")
    app_signatures = list(signed.reviewed_by)

    # The verification file, applied by `tamka_ml.units verify` to the (not yet exported) JSON.
    def stamp(decision: str) -> dict[str, Any]:
        return {"decision": decision, "by": "owner", "role": "kln-nandi lead", "via": VIA}

    rows = lexicon_lines(root, "kln-nandi")
    for row in rows:
        if row["id"] in ("kln-nandi.r10_1", "kln-nandi.r10_3"):  # yes
            row |= {
                "trust": "verified",
                "reviewed_by": ["owner"],
                "verification": stamp("verified"),
            }
        if row["id"] == "kln-nandi.r10_2":  # reject
            row |= {"trust": "rejected", "verification": stamp("rejected")}
    write_lexicon(root, "kln-nandi", rows)
    report = load_content(db, root)
    db.commit()
    assert report.kept_in_app == ["kln-nandi.r10_1", "kln-nandi.r10_2"]
    trust = {
        lid: (lx.trust, lx.reviewed_by)
        for lid in ("kln-nandi.r10_1", "kln-nandi.r10_2", "kln-nandi.r10_3")
        if (lx := db.get(Lexeme, lid)) is not None
    }
    assert trust == {
        "kln-nandi.r10_1": (TrustStatus.rejected, []),  # rejected in the app: stays rejected
        "kln-nandi.r10_2": (TrustStatus.verified, app_signatures),  # verified in the app
        "kln-nandi.r10_3": (TrustStatus.verified, ["owner"]),  # pending: the file decides
    }
    assert open_lexeme_task(db, "kln-nandi.r10_3") is None
    assert load_content(db, root).changed == 0
