"""M8-06 generator v2: sentence mode, the length check and tagged rejection reasons.

Fake LLM and fake back-translator (no API call, no model download). The sentences are copied from
existing content (generated `sw.u02.l02.g93dc69.*` items in content/sw/unit-02-market.json, all
built from verified fixture entries); unknown words are an obvious placeholder token, and the
segmentation unit tests use placeholder "words" that are no language at all.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tamka_ml.generate.checks import (
    Outcome,
    RejectionTag,
    SentenceRules,
    Thresholds,
    legacy_tag,
    run_checks,
    segment,
    word_count,
)
from tamka_ml.generate.cli import main
from tamka_ml.generate.content import Lexeme, Spec, SpecError, check_spec, load_tree, retrieve
from tamka_ml.generate.drafting import parse_drafts
from tests.test_generate import (
    BT,
    CONFIG,
    DRAFTS,
    PLACEHOLDER,
    RUN_ID,
    TARGETS,
    FakeBackTranslator,
    FakeMessages,
    draft_row,
    lesson_items,
    reply,
)

REPO = Path(__file__).resolve().parents[2]
CONFIG_V2 = REPO / "ml" / "configs" / "generate.v2.yaml"
GOLDEN = Path(__file__).parent / "fixtures" / "generated" / "sw" / "unit-02-market.json"
LESSON = "sw.u02.l02"
SENTENCE_TARGETS = "sw.nataka,sw.nyanya"
DISTRACTORS = ["sw.bei_gani", "sw.asante_sana", "sw.habari_yako"]
SENTENCES = [
    draft_row("Nataka nyanya", "I want tomatoes", ["sw.nataka", "sw.nyanya"], DISTRACTORS, 0.95),
    # the model forgot sw.tatu: the split links it anyway
    draft_row("Nataka nyanya tatu", "I want three tomatoes", ["sw.nataka", "sw.nyanya"],
              DISTRACTORS),
    draft_row("nyanya", "tomatoes", ["sw.nyanya"], DISTRACTORS),  # one word: too short
    draft_row(f"Nataka {PLACEHOLDER}", "I want something", ["sw.nataka"], DISTRACTORS),
]  # fmt: skip
SENTENCE_BT = FakeBackTranslator(
    {
        "Nataka nyanya": "I want tomatoes",
        "Nataka nyanya tatu": "I want three tomatoes.",
        "nyanya": "tomatoes",
        f"Nataka {PLACEHOLDER}": "I want something",
    }
)
# Which tags can explain a failed check (a malformed draft can fail several at once).
CHECK_TAGS = {
    "lexicon_coverage": {"coverage_unverified_token", "coverage_below_threshold"},
    "length": {"length"},
    "back_translation": {
        "back_translation_low",
        "back_translation_unavailable",
        "back_translation_missing",
    },
    "confidence": {"low_confidence"},
    "characters": {"bad_characters"},
    "grounding": {"ungrounded", "bad_distractors", "options_not_distinct"},
    "novelty": {"duplicate"},
}


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    monkeypatch.delenv("GEN_MAX_COST_USD", raising=False)
    monkeypatch.setenv("LLM_MODEL", "claude-opus-5-5")


@pytest.fixture
def content(tmp_path: Path) -> Path:
    root = tmp_path / "content"
    shutil.copytree(REPO / "apps" / "api" / "tests" / "fixtures" / "content", root)
    return root


def sentence_outcomes(
    content: Path,
    rows: list[dict[str, Any]],
    *,
    rules: SentenceRules | None = None,
    type_: str = "choose_meaning",
    bt: FakeBackTranslator = SENTENCE_BT,
) -> list[Outcome]:
    tree = load_tree(content)
    spec = Spec("sw", LESSON, type_, tuple(SENTENCE_TARGETS.split(",")), len(rows), "sentence")
    return run_checks(
        parse_drafts(reply(rows)),
        spec,
        retrieve(spec, tree),
        thresholds=Thresholds(),
        backtranslator=bt,
        audio=True,
        sentence=rules or SentenceRules(),
        seed=13,
        run_id=RUN_ID,
    )


def cli(content: Path, tmp_path: Path, fake: FakeMessages, *extra: str, **kw: str) -> int:
    args = {"config": str(CONFIG_V2), "type": "choose_meaning", "lexemes": SENTENCE_TARGETS} | kw
    return main(
        [
            "--config", args["config"], "--lang", "sw", "--lesson", LESSON, "--type", args["type"],
            "--lexemes", args["lexemes"], "--n", "4", "--content", str(content),
            "--records", str(tmp_path / "records"), "--run-id", RUN_ID,
            "--cache-dir", str(tmp_path / "cache"), "--mode", "sentence", *extra,
        ],
        client=SimpleNamespace(messages=fake),
        backtranslator=SENTENCE_BT,
    )  # fmt: skip


def record_lines(tmp_path: Path) -> list[dict[str, Any]]:
    path = tmp_path / "records" / f"{RUN_ID}.jsonl"
    return [json.loads(x) for x in path.read_text("utf-8").splitlines()]


# ── coverage on sentences: whole verified entries ──────────────────────────────────────


def _lex(id_: str, text: str) -> Lexeme:
    return Lexeme(id_, "xx", text, "gloss", "verified")


def test_segment_splits_into_whole_entries() -> None:
    entries = [_lex("x.a", "Zza"), _lex("x.bc", "zzb zzc"), _lex("x.b", "zzb")]
    assert segment("Zza zzb zzc.", entries) == (["x.a", "x.bc"], [])  # fewest pieces
    assert segment("zzb zza", entries) == (["x.b", "x.a"], [])
    # zzc only occurs inside the entry "zzb zzc": alone it is an unverified token
    assert segment("zza zzc", entries) == (None, ["zzc"])
    assert segment(f"zza {PLACEHOLDER}", entries) == (None, [PLACEHOLDER])
    # every token is inside some entry, but no left-to-right split exists
    overlapping = [_lex("x.ab", "zza zzb"), _lex("x.bc", "zzb zzc")]
    assert segment("zza zzb zzc", overlapping) == (None, [])
    assert segment("", entries) == (None, [])
    # NFC + casefold before matching, as everywhere (CLAUDE.md rule 3)
    assert segment("ZZA", entries) == (["x.a"], [])
    assert word_count("Zza, zzb zzc?") == 3


def test_segment_on_verified_fixture_entries(content: Path) -> None:
    verified = load_tree(content).verified("sw")
    assert segment("Nataka nyanya tatu", verified) == (["sw.nataka", "sw.nyanya", "sw.tatu"], [])
    assert segment("Nyanya bei gani?", verified) == (["sw.nyanya", "sw.bei_gani"], [])


def test_unverified_words_never_count(content: Path) -> None:
    """A pending entry is not in the verified lexicon, so its word is an unverified token."""
    lexicon = content / "lexicon" / "sw.jsonl"
    rows = [json.loads(line) for line in lexicon.read_text("utf-8").splitlines() if line.strip()]
    for row in rows:
        if row["id"] == "sw.tatu":
            row["trust"] = "pending_review"
            row.pop("reviewed_by", None)
    lexicon.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    (_, three, *_) = sentence_outcomes(content, SENTENCES)
    assert not three.accepted
    assert three.checks["lexicon_coverage"]["unknown"] == ["tatu"]
    assert three.tags == ["coverage_unverified_token"]


# ── the checks in sentence mode ────────────────────────────────────────────────────────


def test_sentence_checks(content: Path) -> None:
    two, three, short, unknown = sentence_outcomes(content, SENTENCES)
    assert two.accepted and two.rejections == []
    assert two.checks["length"] == {"passed": True, "words": 2, "min": 2, "max": 5}
    assert two.checks["lexicon_coverage"] == {
        "passed": True,
        "value": 1.0,
        "split": ["sw.nataka", "sw.nyanya"],
    }
    assert two.item is not None and two.item["prompt"] == {"text": "Nataka nyanya", "audio": True}
    assert three.accepted and three.item is not None
    assert three.item["lexemes"] == ["sw.nataka", "sw.nyanya", "sw.tatu"]

    assert not short.accepted and short.tags == ["length"]
    assert short.reasons == ["1 words; a sentence has 2 to 5"]
    assert short.checks["length"]["passed"] is False

    assert not unknown.accepted and unknown.tags == ["coverage_unverified_token"]
    assert unknown.reasons == [f"word not in lexicon: {PLACEHOLDER}"]


def test_length_bounds_are_configurable(content: Path) -> None:
    two, three, *_ = sentence_outcomes(content, SENTENCES, rules=SentenceRules(2, 2))
    assert two.accepted
    assert three.tags == ["length"] and three.checks["length"]["words"] == 3
    with pytest.raises(ValueError, match="min_words"):
        SentenceRules(3, 2)


def test_sentence_distractors_are_verified_entries(content: Path) -> None:
    (o,) = sentence_outcomes(content, SENTENCES[:1], type_="choose_target")
    assert o.accepted and o.item is not None
    texts = {x.text for x in load_tree(content).verified("sw")}
    options = o.item["answer"]["options"]
    assert options[o.item["answer"]["correct"]] == "Nataka nyanya"
    assert set(options) - {"Nataka nyanya"} <= texts and len(options) == 4
    # a word of the sentence can't be its own distractor
    rows = [draft_row("Nataka nyanya", "I want tomatoes", ["sw.nataka"], ["sw.nyanya"])]
    (o,) = sentence_outcomes(content, rows)
    assert "distractor sw.nyanya is one of the item's own lexemes" in o.reasons
    assert o.tags == ["bad_distractors"]


# ── every rejection carries a tag ──────────────────────────────────────────────────────


def phrase_outcomes(
    content: Path, rows: list[dict[str, Any]], bt: FakeBackTranslator = BT
) -> list[Outcome]:
    tree = load_tree(content)
    spec = Spec("sw", "sw.u01.l01", "choose_meaning", tuple(TARGETS.split(",")), len(rows))
    return run_checks(
        parse_drafts(reply(rows)),
        spec,
        retrieve(spec, tree),
        thresholds=Thresholds(),
        backtranslator=bt,
        audio=True,
        seed=13,
        run_id=RUN_ID,
    )


REJECTED_PHRASES = [
    *DRAFTS[1:],  # unknown word, low confidence, low back-translation, duplicate
    {"target": "", "confidence": "high"},  # malformed (and nothing to back-translate)
    draft_row("?", "a question", ["sw.asante"], ["sw.ndiyo"]),  # no tokens: coverage 0
    draft_row("Asante", "thank you\u0007", ["sw.asante"], ["sw.ndiyo"]),  # non-printable English
    draft_row("Asante", "thank you", ["sw.karibu"], ["sw.ndiyo"]),  # lexeme not in the text
    draft_row("Asante", "thank you", ["sw.asante"], ["sw.zz"]),  # distractor not verified
    draft_row("Asante", "yes", ["sw.asante"], ["sw.ndiyo"]),  # distractor gloss = the answer
]


def test_every_rejection_path_has_a_tag(content: Path) -> None:
    outs = phrase_outcomes(content, REJECTED_PHRASES)
    outs += phrase_outcomes(content, DRAFTS[:1], bt=FakeBackTranslator({}, langs=()))
    outs += sentence_outcomes(content, SENTENCES)
    seen: set[str] = set()
    for o in outs:
        assert len(o.rejections) == len(o.reasons)
        assert all(isinstance(r.tag, RejectionTag) for r in o.rejections)
        if not o.accepted:
            assert o.tags, f"untagged rejection: {o.draft.target!r}"
        for name, check in o.checks.items():
            if check.get("passed") is False:
                explained = CHECK_TAGS[name] | {"malformed_draft"}
                assert explained & set(o.tags), f"{name} failed without a tag: {o.reasons}"
        seen.update(o.tags)
    assert seen == {t.value for t in RejectionTag}


def test_legacy_messages_map_to_the_same_tags(content: Path) -> None:
    """M8-01 run records have messages only; calibration infers their tags from the wording."""
    outs = phrase_outcomes(content, REJECTED_PHRASES)
    outs += phrase_outcomes(content, DRAFTS[:1], bt=FakeBackTranslator({}, langs=()))
    new_in_v2 = {RejectionTag.BACK_TRANSLATION_MISSING}
    for r in (r for o in outs for r in o.rejections if r.tag not in new_in_v2):
        assert legacy_tag(r.message) == r.tag, r.message
    committed = REPO / "ml" / "generated" / "2026-11-23T1102Z-93dc69.jsonl"
    rejected = [
        json.loads(x)
        for x in committed.read_text("utf-8").splitlines()
        if '"status": "rejected"' in x
    ]
    assert [legacy_tag(m) for d in rejected for m in d["reasons"]] == [
        RejectionTag.BACK_TRANSLATION_LOW
    ]


# ── retrieval and prompt ──────────────────────────────────────────────────────────────


def test_sentence_prompt_uses_only_verified_entries(content: Path, tmp_path: Path) -> None:
    lexicon = content / "lexicon" / "sw.jsonl"
    rows = [json.loads(line) for line in lexicon.read_text("utf-8").splitlines() if line.strip()]
    for row in rows:
        if row["id"] == "sw.vitunguu":
            row["trust"] = "pending_review"
            row.pop("reviewed_by", None)
    lexicon.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    fake = FakeMessages(reply(SENTENCES))
    assert cli(content, tmp_path, fake, "--dry-run") == 0
    prompt = fake.requests[0]["messages"][0]["content"]
    assert "sentence of 2 to 5 words, built only from whole glossary entries" in prompt
    assert "do not add, drop or change any prefix, suffix or ending" in prompt
    assert "sw.nataka: “Nataka” = “I want”" in prompt
    assert "vitunguu" not in prompt  # pending: never shown to the model
    # multi-word examples first (sw.u02.l02.i01 "Bei gani?" is verified, two words)
    examples = prompt.split("for style:\n", 1)[1].split("\n\n", 1)[0].splitlines()
    assert json.loads(examples[0])["prompt"]["text"] == "Bei gani?"


def test_sentence_mode_needs_a_v2_config(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeMessages(reply(SENTENCES))
    assert cli(content, tmp_path, fake, config=str(CONFIG)) == 2 and not fake.requests
    assert "--mode sentence needs a version 2 config" in capsys.readouterr().err
    tree = load_tree(content)
    with pytest.raises(SpecError, match="unknown mode"):
        check_spec(Spec("sw", LESSON, "choose_meaning", ("sw.nataka",), 2, "poem"), tree, {}, 20)


# ── CLI end to end ───────────────────────────────────────────────────────────────────


def test_cli_sentence_end_to_end(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = lesson_items(content, "sw/unit-02-market.json", LESSON)
    assert cli(content, tmp_path, FakeMessages(reply(SENTENCES))) == 0
    out = capsys.readouterr().out
    assert "2 of 4 drafts accepted for sw.u02.l02 (choose_meaning, sentence mode)" in out
    assert "- [length] 1 words; a sentence has 2 to 5" in out
    assert f"- [coverage_unverified_token] word not in lexicon: {PLACEHOLDER}" in out

    items = lesson_items(content, "sw/unit-02-market.json", LESSON)
    assert items[: len(old)] == old
    new = items[len(old) :]
    assert [i["prompt"]["text"] for i in new] == ["Nataka nyanya", "Nataka nyanya tatu"]
    for item in new:
        assert item["trust"] == "pending_review" and item["provenance"]["mode"] == "sentence"
        assert item["provenance"]["checks"]["length"]["passed"] is True

    run, *drafts = record_lines(tmp_path)
    assert run["spec"]["mode"] == "sentence"
    assert run["sentence"] == {"min_words": 2, "max_words": 5}
    assert [d["reason_tags"] for d in drafts] == [[], [], ["length"], ["coverage_unverified_token"]]
    assert drafts[2]["rejections"] == [
        {"tag": "length", "message": "1 words; a sentence has 2 to 5"}
    ]
    produced = (content / "sw" / "unit-02-market.json").read_text("utf-8")
    if os.environ.get("TAMKA_UPDATE_GOLDEN"):
        GOLDEN.write_text(produced, "utf-8")
    assert produced == GOLDEN.read_text("utf-8"), "rerun with TAMKA_UPDATE_GOLDEN=1"


def test_sentence_output_validates_against_the_schema(content: Path, tmp_path: Path) -> None:
    """The content validator (scripts/validate_content.py) accepts the exported sentence items.
    It needs jsonschema, which CI's scripts job has; skipped where it isn't installed."""
    pytest.importorskip("jsonschema")
    assert cli(content, tmp_path, FakeMessages(reply(SENTENCES))) == 0
    shutil.rmtree(content / "schema")
    shutil.copytree(REPO / "content" / "schema", content / "schema")
    done = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "validate_content.py"), str(content)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
