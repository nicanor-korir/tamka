"""P4 unit builder (`python -m tamka_ml.units`): topics, template items, sentence drafts.

Content is the API's frozen fixture copy (apps/api/tests/fixtures/content) in a tmp dir. The Nandi
words in `fixtures/units/kln-nandi-hollis.jsonl` are lines copied verbatim from
content/lexicon/kln-nandi.jsonl (Hollis 1909), with `trust` set to verified for these tests only:
no Kenyan-language text is written here. The LLM and the back-translator are fakes.
"""

import json
import re
import shutil
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from tamka_ml.units.cli import audio_from_api, main, parse_units
from tamka_ml.units.outline import load_config, suggest_topic
from tamka_ml.units.planner import append_lessons_text, lesson_sizes
from tamka_ml.units.templates import Word, clash, pick_distractors
from tests.test_generate import FakeMessages, reply, snapshot
from tests.test_generate_sentence import SENTENCE_BT, SENTENCES

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "apps" / "api" / "tests" / "fixtures" / "content"
HOLLIS = Path(__file__).parent / "fixtures" / "units" / "kln-nandi-hollis.jsonl"
CONFIG = REPO / "ml" / "configs" / "units.v1.yaml"
GOLDEN = Path(__file__).parent / "fixtures" / "units" / "kln-nandi" / "unit-06-family.json"
RUN_ID = "2026-11-24T1200Z-abc123"
FAMILY = [
    "kln-nandi.lakwet",
    "kln-nandi.kwanda",
    "kln-nandi.chereret",
    "kln-nandi.kiplekwet",
    "kln-nandi.ngetet",
    "kln-nandi.lemindet",
    "kln-nandi.ingogiet",
    "kln-nandi.kametit",
]
NUMBERS = ["kln-nandi.akenge", "kln-nandi.somok", "kln-nandi.angwan", "kln-nandi.mut"]
WITH_AUDIO = ["kln-nandi.lakwet", "kln-nandi.kwanda", "kln-nandi.chamgei", "kln-nandi.iamunee"]


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GITHUB_EVENT_NAME", "GEN_MAX_COST_USD", "UNITS_MAX_COST_USD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_MODEL", "claude-opus-5-5")


@pytest.fixture
def content(tmp_path: Path) -> Path:
    """The API fixture content + the Hollis rows; the family words have a topic."""
    root = tmp_path / "content"
    shutil.copytree(FIXTURE, root)
    path = root / "lexicon" / "kln-nandi.jsonl"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.rstrip("\n") + "\n" + HOLLIS.read_text(encoding="utf-8"), "utf-8")
    topics_file(root, "kln-nandi", dict.fromkeys(FAMILY, "family"))
    return root


def topics_file(content: Path, lang: str, words: Mapping[str, str | None]) -> None:
    path = content / "topics" / f"{lang}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"lang": lang, "words": words}), encoding="utf-8")


def audio_file(tmp_path: Path, ids: list[str]) -> Path:
    path = tmp_path / "audio.txt"
    path.write_text("# word ids with a clip\n" + "\n".join(ids) + "\n", encoding="utf-8")
    return path


def run(content: Path, tmp_path: Path, *args: str, client: Any = None) -> int:
    extra = ["--records", str(tmp_path / "records" / "units")] if args[0] == "build" else []
    if args[0] == "build" and "--run-id" not in args:
        extra += ["--run-id", RUN_ID, "--cache-dir", str(tmp_path / "cache")]
    return main(
        [*args, "--config", str(CONFIG), "--content", str(content), *extra],
        client=client,
        backtranslator=SENTENCE_BT,
    )


def unit(content: Path, rel: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((content / rel).read_text(encoding="utf-8"))
    return data


def lexicon(content: Path, lang: str) -> dict[str, dict[str, Any]]:
    lines = (content / "lexicon" / f"{lang}.jsonl").read_text("utf-8").splitlines()
    return {r["id"]: r for r in (json.loads(x) for x in lines if x.strip())}


class NoLlm:
    """A client that fails the test if anything calls the model."""

    @property
    def messages(self) -> Any:
        raise AssertionError("template-only builds must not call the LLM")


# ── units: small pieces ────────────────────────────────────────────────────────────────────


def test_lesson_sizes() -> None:
    assert lesson_sizes(1, 3, 2) == []
    assert lesson_sizes(2, 3, 2) == [2]
    assert lesson_sizes(4, 3, 2) == [2, 2]
    assert lesson_sizes(7, 3, 2) == [3, 2, 2]
    assert all(2 <= s <= 3 for n in range(2, 40) for s in lesson_sizes(n, 3, 2))
    assert all(sum(lesson_sizes(n, 3, 2)) == n for n in range(2, 40))


def test_parse_units() -> None:
    assert parse_units(None) is None and parse_units("") is None
    assert parse_units("1-3,5") == {1, 2, 3, 5}


def test_homographs_and_shared_glosses_clash() -> None:
    hard, go = Word("a", "ui", "hard"), Word("b", "ui", "go")
    baby1, baby2 = Word("c", "chereret", "baby"), Word("d", "kiplekwet", "baby")
    evening, afternoon = Word("e", "x", "evening"), Word("f", "y", "afternoon, evening")
    assert clash(hard, go) and clash(baby1, baby2) and clash(evening, afternoon)
    assert not clash(hard, baby1)
    chosen = pick_distractors(baby1, [[baby2, go, hard]], seed="s", k=3)
    assert baby2 not in chosen and not (go in chosen and hard in chosen)


def test_topic_suggestions_are_deterministic() -> None:
    config = load_config(CONFIG)
    rows = lexicon(FIXTURE.parent.parent.parent.parent.parent / "content", "kln-nandi")
    assert suggest_topic(rows["kln-nandi.taman"], config) == ("numbers", "part of speech number")
    assert suggest_topic(rows["kln-nandi.kametit"], config)[0] == "family"
    assert suggest_topic(rows["kln-nandi.ui"], config) == (None, "no keyword matched")
    cand = {**rows["kln-nandi.ui"], "provenance": {"source": "ai-candidate", "topic": "work"}}
    assert suggest_topic(cand, config)[0] == "work"


def test_audio_from_api_pages_and_keeps_words_with_a_clip() -> None:
    pages: dict[str, dict[str, Any]] = {
        "": {"items": [{"id": "sw.a", "lang": "sw", "audio_url": "u"},
                       {"id": "sw.b", "lang": "sw"}], "next_cursor": "c2"},
        "c2": {"items": [{"id": "sw.c", "lang": "sw", "audio_url": "u"}], "next_cursor": None},
    }  # fmt: skip
    seen: list[str] = []

    def fetch(url: str) -> dict[str, Any]:
        seen.append(url)
        cursor = re.search(r"cursor=([^&]+)", url)
        return pages[cursor.group(1) if cursor else ""]

    assert audio_from_api("https://example.test/api", "sw", fetch) == {"sw.a", "sw.c"}
    assert seen[0] == "https://example.test/api/v1/lexicon?lang=sw&limit=100"


def test_append_keeps_hand_formatted_bytes() -> None:
    text = '{ "id": "x.u01", "lessons": [\n    { "id": "x.u01.l01", "items": [] }\n  ]\n}\n'
    out = append_lessons_text(text, [{"id": "x.u01.l02", "items": []}])
    assert out.startswith('{ "id": "x.u01", "lessons": [\n    { "id": "x.u01.l01", "items": [] }')
    assert [les["id"] for les in json.loads(out)["lessons"]] == ["x.u01.l01", "x.u01.l02"]
    assert out.endswith("\n  ]\n}\n")


# ── topics ─────────────────────────────────────────────────────────────────────────────────


def test_topics_prefills_and_never_overwrites(content: Path, tmp_path: Path) -> None:
    assert run(content, tmp_path, "topics", "--lang", "kln-nandi") == 0
    path = content / "topics" / "kln-nandi.yaml"
    words = yaml.safe_load(path.read_text("utf-8"))["words"]
    assert set(words) == set(lexicon(content, "kln-nandi"))
    assert words["kln-nandi.chamgei"] == "greetings"  # taught in kln-nandi.u01
    assert words["kln-nandi.taman"] == "numbers" and words["kln-nandi.kametit"] == "family"
    assert words["kln-nandi.ui"] is None

    # The owner edits one entry and deletes another: a re-run restores only the deleted one.
    text = path.read_text("utf-8")
    text = text.replace("kln-nandi.kametit: family", "kln-nandi.kametit: feelings")
    text = "\n".join(x for x in text.splitlines() if not x.startswith("  kln-nandi.taman:"))
    path.write_text(text + "\n", "utf-8")
    assert run(content, tmp_path, "topics", "--lang", "kln-nandi") == 0
    words = yaml.safe_load(path.read_text("utf-8"))["words"]
    assert words["kln-nandi.kametit"] == "feelings" and words["kln-nandi.taman"] == "numbers"
    before = path.read_bytes()
    assert run(content, tmp_path, "topics", "--lang", "kln-nandi") == 0
    assert path.read_bytes() == before


def test_unknown_topic_is_refused(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    topics_file(content, "kln-nandi", {"kln-nandi.kametit": "astronomy"})
    assert run(content, tmp_path, "plan", "--lang", "kln-nandi") == 2
    assert "unknown topics" in capsys.readouterr().err


def test_refuses_languages_outside_the_outline(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(content, tmp_path, "plan", "--lang", "ki") == 2
    assert "--lang must be one of" in capsys.readouterr().err


# ── plan ───────────────────────────────────────────────────────────────────────────────────


def test_plan_writes_nothing_and_reports_the_outline(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = snapshot(content)
    assert run(content, tmp_path, "plan", "--lang", "kln-nandi") == 0
    assert snapshot(content) == before and not (tmp_path / "records").exists()
    out = capsys.readouterr().out
    assert re.search(r"kln-nandi\.u06 +family +new +8 +8 ", out) and "audio unknown" in out
    assert "+ kln-nandi.u06.l01" in out
    # Numbers (pos number) aren't in the topic file and aren't candidates: unassigned.
    assert "Unassigned verified words (" in out and "kln-nandi.taman" in out
    assert "Sentence drafts (--sentences): " in out


# ── build: template items ──────────────────────────────────────────────────────────────────


def build_family(content: Path, tmp_path: Path, *extra: str) -> int:
    audio = audio_file(tmp_path, WITH_AUDIO)
    return run(
        content, tmp_path, "build", "--lang", "kln-nandi", "--audio-ids", str(audio), *extra,
        client=NoLlm(),
    )  # fmt: skip


def test_build_writes_template_items_from_verified_words_only(
    content: Path, tmp_path: Path
) -> None:
    before = snapshot(content)
    assert build_family(content, tmp_path) == 0
    changed = {k for k, v in snapshot(content).items() if before.get(k) != v}
    assert changed == {"kln-nandi/unit-06-family.json"}

    data = unit(content, "kln-nandi/unit-06-family.json")
    assert (data["id"], data["position"], data["title"]) == ("kln-nandi.u06", 6, "Family")
    words = lexicon(content, "kln-nandi")
    lessons = data["lessons"]
    assert [les["id"] for les in lessons] == [f"kln-nandi.u06.l0{n}" for n in (1, 2, 3)]
    assert [les["position"] for les in lessons] == [1, 2, 3]
    taught = [lid for les in lessons for i in les["items"] for lid in i["lexemes"]]
    assert set(FAMILY) <= set(taught)
    for les in lessons:
        assert 5 <= len(les["items"]) <= 10 and les["items"][-1]["type"] == "match_pairs"
        for n, item in enumerate(les["items"], 1):
            assert item["id"] == f"{les['id']}.i{n:02d}"
            assert item["trust"] == "pending_review" and "reviewed_by" not in item
            assert all(words[x]["trust"] == "verified" for x in item["lexemes"])
            prov = item["provenance"]
            assert prov["source"] == "template" and prov["template"] == "units-template.v1"
            assert prov["lexeme_ids"] == item["lexemes"] and prov["run_id"] == RUN_ID
            check_options(item, words)


def check_options(item: dict[str, Any], words: dict[str, dict[str, Any]]) -> None:
    """Every string comes from a verified lexeme; no two options can be confused."""
    texts = {w["text"]: w for w in words.values() if w["trust"] == "verified"}
    glosses = {w["gloss_en"]: w for w in words.values() if w["trust"] == "verified"}
    word: str = item["lexemes"][0]
    if item["type"] == "choose_meaning":
        assert item["prompt"]["text"] == words[word]["text"]
        assert item["prompt"].get("audio", False) == (word in WITH_AUDIO)
        options = item["answer"]["options"]
        assert options[item["answer"]["correct"]] == words[word]["gloss_en"]
        assert all(o in glosses for o in options) and len(set(options)) == len(options)
        ids = item["provenance"]["distractor_ids"]
        assert sorted(words[d]["gloss_en"] for d in ids) == sorted(
            o for i, o in enumerate(options) if i != item["answer"]["correct"]
        )
        assert len({Word(d, words[d]["text"], words[d]["gloss_en"]) for d in ids}) == len(ids)
        everyone = [word, *ids]
        assert not any(
            clash(Word(a, words[a]["text"], words[a]["gloss_en"]),
                  Word(b, words[b]["text"], words[b]["gloss_en"]))
            for i, a in enumerate(everyone) for b in everyone[i + 1 :]
        )  # fmt: skip
    elif item["type"] == "choose_target":
        assert item["prompt"]["text_en"] == words[word]["gloss_en"]
        options = item["answer"]["options"]
        assert options[item["answer"]["correct"]] == words[word]["text"]
        assert all(o in texts for o in options) and len(set(options)) == len(options)
    elif item["type"] == "listen_type":
        assert word in WITH_AUDIO
        assert item["answer"]["accepted"] == [words[word]["text"]]
        assert item["prompt"] == {"audio": True, "hint_en": words[word]["gloss_en"]}
    else:
        pairs = item["answer"]["pairs"]
        assert 3 <= len(pairs) <= 5
        assert [p[0] for p in pairs] == [words[x]["text"] for x in item["lexemes"]]
        assert [p[1] for p in pairs] == [words[x]["gloss_en"] for x in item["lexemes"]]
        assert len({p[1] for p in pairs}) == len(pairs) and len({p[0] for p in pairs}) == len(pairs)


def test_listen_type_only_where_audio_exists(content: Path, tmp_path: Path) -> None:
    assert build_family(content, tmp_path) == 0
    items = [i for les in unit(content, "kln-nandi/unit-06-family.json")["lessons"]
             for i in les["items"]]  # fmt: skip
    listened = {i["lexemes"][0] for i in items if i["type"] == "listen_type"}
    assert listened == {"kln-nandi.lakwet", "kln-nandi.kwanda"}


def test_build_matches_golden_file(content: Path, tmp_path: Path) -> None:
    """scripts/tests validates this golden file against the content schema and rules."""
    assert build_family(content, tmp_path) == 0
    produced = (content / "kln-nandi" / "unit-06-family.json").read_text("utf-8")
    if __import__("os").environ.get("TAMKA_UPDATE_GOLDEN"):
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(produced, "utf-8")
    assert produced == GOLDEN.read_text("utf-8"), "rerun with TAMKA_UPDATE_GOLDEN=1"


def test_build_is_idempotent_and_grows_with_new_verified_words(
    content: Path, tmp_path: Path
) -> None:
    assert build_family(content, tmp_path) == 0
    first = snapshot(content)
    assert build_family(content, tmp_path, "--run-id", "2026-11-24T1300Z-def456") == 0
    assert snapshot(content) == first  # nothing new to teach: nothing written

    # Two numbers get a topic: one new lesson in a new unit; the family unit is untouched.
    topics = dict.fromkeys(FAMILY, "family") | dict.fromkeys(NUMBERS[:2], "numbers")
    topics_file(content, "kln-nandi", topics)
    assert run(content, tmp_path, "build", "--lang", "kln-nandi", "--run-id",
               "2026-11-24T1400Z-0a0b0c", client=NoLlm()) == 0  # fmt: skip
    after = snapshot(content)
    assert after["kln-nandi/unit-06-family.json"] == first["kln-nandi/unit-06-family.json"]
    numbers = unit(content, "kln-nandi/unit-03-numbers.json")
    assert [les["id"] for les in numbers["lessons"]] == ["kln-nandi.u03.l01"]
    record = json.loads(
        (tmp_path / "records" / "units" / "2026-11-24T1400Z-0a0b0c.json").read_text()
    )
    assert record["template_items"] == len(numbers["lessons"][0]["items"])
    assert record["sentences"]["enabled"] is False and record["sentences"]["runs"] == []


def test_a_single_new_word_waits(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    topics_file(content, "kln-nandi", {"kln-nandi.taman": "numbers"})
    before = snapshot(content)
    assert run(content, tmp_path, "build", "--lang", "kln-nandi", client=NoLlm()) == 0
    assert snapshot(content) == before
    assert "waits for one more verified word: kln-nandi.taman" in capsys.readouterr().out


def test_homographs_are_never_options_together(content: Path, tmp_path: Path) -> None:
    words = ["kln-nandi.ui", "kln-nandi.ui_go", *NUMBERS]
    topics_file(content, "kln-nandi", dict.fromkeys(words, "numbers"))
    assert run(content, tmp_path, "build", "--lang", "kln-nandi", client=NoLlm()) == 0
    lex = lexicon(content, "kln-nandi")
    for les in unit(content, "kln-nandi/unit-03-numbers.json")["lessons"]:
        for item in les["items"]:
            if item["type"] == "choose_target":
                assert item["answer"]["options"].count("ui") <= 1
            if item["type"] == "match_pairs":
                assert [p[0] for p in item["answer"]["pairs"]].count("ui") <= 1
            if item["type"] == "choose_meaning":
                ids = [item["lexemes"][0], *item["provenance"]["distractor_ids"]]
                assert not {"kln-nandi.ui", "kln-nandi.ui_go"} <= set(ids)
                assert len({lex[i]["text"] for i in ids}) == len(ids)


def test_existing_unit_gets_lessons_appended_and_keeps_its_bytes(
    content: Path, tmp_path: Path
) -> None:
    path = content / "kln-nandi" / "unit-01-greetings.json"
    # A hand-formatted file (like the real Nandi unit): the appended lessons must not reflow it.
    original = json.loads(path.read_text("utf-8"))
    text = json.dumps(original, ensure_ascii=False, indent=2).replace(
        '"position": 1,\n', '"position": 1,  \n', 1
    )
    path.write_text(text + "\n", "utf-8")
    topics_file(content, "kln-nandi", dict.fromkeys(FAMILY[:2], "greetings"))
    assert run(content, tmp_path, "build", "--lang", "kln-nandi", client=NoLlm()) == 0
    after = path.read_text("utf-8")
    head = text[: text.rstrip().rstrip("}").rstrip().rstrip("]").rstrip().rindex("}") + 1]
    assert after.startswith(head)
    data = json.loads(after)
    assert data["lessons"][: len(original["lessons"])] == original["lessons"]
    new = data["lessons"][len(original["lessons"]) :]
    last = original["lessons"][-1]
    assert [les["id"] for les in new] == [last["id"][:-2] + f"{int(last['id'][-2:]) + 1:02d}"]
    assert new[0]["position"] == last["position"] + 1


def test_auto_verify_is_off_unless_asked(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert build_family(content, tmp_path, "--auto-verify-templates") == 0
    items = [i for les in unit(content, "kln-nandi/unit-06-family.json")["lessons"]
             for i in les["items"]]  # fmt: skip
    assert {i["trust"] for i in items} == {"verified"}
    assert {tuple(i["reviewed_by"]) for i in items} == {("auto:units-template.v1",)}
    assert "The owner has not approved this" in capsys.readouterr().out


def test_dry_run_writes_nothing(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = snapshot(content)
    assert build_family(content, tmp_path, "--dry-run") == 0
    assert snapshot(content) == before and not (tmp_path / "records").exists()
    out = capsys.readouterr().out
    assert "would write" in out and "dry run: nothing written" in out


# ── build: sentence drafts (fake LLM) ──────────────────────────────────────────────────────


SW_MARKET = dict.fromkeys(
    ["sw.nataka", "sw.nyanya", "sw.vitunguu", "sw.shilingi", "sw.sokoni", "sw.bei_gani"], "market"
)


def test_sentences_one_call_per_lesson_then_idempotent(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeMessages(reply(SENTENCES))
    client = SimpleNamespace(messages=fake)
    args = ("build", "--lang", "sw", "--units", "2", "--sentences", "--max-cost", "1.0")
    assert run(content, tmp_path, *args, client=client) == 0
    market = unit(content, "sw/unit-02-market.json")
    lessons = {les["id"]: les for les in market["lessons"]}
    calls = len(fake.requests)
    assert calls == len(lessons)  # every lesson teaches verified words; none had sentences
    drafted = [i for les in lessons.values() for i in les["items"] if ".g" in i["id"]]
    sentences = [i for i in drafted if i["provenance"].get("mode") == "sentence"]
    assert sentences and all(i["trust"] == "pending_review" for i in sentences)
    words = lexicon(content, "sw")
    assert all(words[x]["trust"] == "verified" for i in sentences for x in i["lexemes"])
    for request in fake.requests:  # retrieval stays on the unit: its words are the targets
        prompt = request["messages"][0]["content"]
        targets = prompt.split("Target words", 1)[1].split("Verified glossary", 1)[0]
        assert "sw.nyanya" in targets and "sw.asante" not in targets
    record = json.loads((tmp_path / "records" / "units" / f"{RUN_ID}.json").read_text())
    assert len(record["sentences"]["runs"]) == calls
    assert record["sentences"]["cost"]["api_calls"] == calls
    assert (
        (tmp_path / "records" / record["sentences"]["runs"][0]["run_id"])
        .with_suffix(".jsonl")
        .exists()
    )

    # Re-running: lessons with sentence drafts are skipped (no new call, nothing written).
    after = snapshot(content)
    again = ("build", "--lang", "sw", "--units", "2", "--sentences", "--run-id",
             "2026-11-24T1500Z-1a2b3c")  # fmt: skip
    capsys.readouterr()
    assert run(content, tmp_path, *again, client=client) == 0
    assert len(fake.requests) == calls + sum(
        1 for les in lessons.values()
        if not any(i["provenance"].get("mode") == "sentence"
                   for i in les["items"] if ".g" in i["id"])
    )  # fmt: skip
    assert all(after[k] == v for k, v in snapshot(content).items() if k != "sw/unit-02-market.json")


def test_template_only_build_makes_no_llm_call(content: Path, tmp_path: Path) -> None:
    topics_file(content, "sw", SW_MARKET)
    assert run(content, tmp_path, "build", "--lang", "sw", client=NoLlm()) == 0


def test_one_cost_cap_for_the_whole_build(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeMessages(reply(SENTENCES))
    args = ("build", "--lang", "sw", "--sentences", "--max-cost", "0.0001")
    assert run(content, tmp_path, *args, client=SimpleNamespace(messages=fake)) == 0
    assert not fake.requests
    assert "stopped at the cost cap" in capsys.readouterr().out
    record = json.loads((tmp_path / "records" / "units" / f"{RUN_ID}.json").read_text())
    assert record["sentences"]["stopped"] and record["sentences"]["runs"] == []


def test_sentences_never_on_pull_request(
    content: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    before = snapshot(content)
    args = ("build", "--lang", "kln-nandi", "--sentences")
    assert run(content, tmp_path, *args, client=NoLlm()) == 2
    assert snapshot(content) == before
    assert "pull_request" in capsys.readouterr().err


def test_distractor_glosses_never_reuse_the_answer(content: Path, tmp_path: Path) -> None:
    """The two "baby" and two "boy" words: neither is ever a wrong option for the other."""
    assert build_family(content, tmp_path) == 0
    for les in unit(content, "kln-nandi/unit-06-family.json")["lessons"]:
        for item in les["items"]:
            if item["type"] in ("choose_meaning", "choose_target"):
                ids = item["provenance"]["distractor_ids"]
                pairs = {("kln-nandi.chereret", "kln-nandi.kiplekwet"),
                         ("kln-nandi.ngetet", "kln-nandi.lemindet")}  # fmt: skip
                for a, b in pairs:
                    assert not ({a, b} <= {item["lexemes"][0], *ids})


def test_an_unusable_reply_skips_that_lesson_only(content: Path, tmp_path: Path) -> None:
    fake = FakeMessages("not json at all")
    args = ("build", "--lang", "sw", "--units", "2", "--sentences", "--max-cost", "1.0")
    assert run(content, tmp_path, *args, client=SimpleNamespace(messages=fake)) == 0
    record = json.loads((tmp_path / "records" / "units" / f"{RUN_ID}.json").read_text())
    runs = record["sentences"]["runs"]
    assert runs and all("error" in r and r["accepted"] == 0 for r in runs)
    assert len(fake.requests) == len(runs)
