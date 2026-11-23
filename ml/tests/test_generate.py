"""M8-01 generation CLI with a fake LLM and a fake back-translator.

Content comes from the API's frozen fixture copy (apps/api/tests/fixtures/content), copied to a
tmp dir. Drafts reuse lexicon strings verbatim, or an obvious placeholder token for an unknown
word: no new Kenyan-language text is written here.
"""

import json
import os
import re
import shutil
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tamka_ml.generate.checks import (
    CHARSETS,
    Thresholds,
    bad_characters,
    coverage,
    nfc,
    run_checks,
)
from tamka_ml.generate.cli import main
from tamka_ml.generate.content import Spec, SpecError, check_spec, load_tree, retrieve
from tamka_ml.generate.drafting import DraftError, parse_drafts
from tamka_ml.generate.export import append_items, finalize, item_id

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "apps" / "api" / "tests" / "fixtures" / "content"
CONFIG = REPO / "ml" / "configs" / "generate.v1.yaml"
GOLDEN = Path(__file__).parent / "fixtures" / "generated" / "sw" / "unit-01-greetings.json"
RUN_ID = "2026-11-23T1200Z-abc123"
PLACEHOLDER = "zzplaceholder"  # not a word in any language: the unknown-token case


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    monkeypatch.delenv("GEN_MAX_COST_USD", raising=False)
    monkeypatch.setenv("LLM_MODEL", "claude-opus-5-5")


@pytest.fixture
def content(tmp_path: Path) -> Path:
    root = tmp_path / "content"
    shutil.copytree(FIXTURE, root)
    return root


class FakeMessages:
    def __init__(self, text: str, stop: str = "end_turn") -> None:
        self.text, self.stop = text, stop
        self.requests: list[dict[str, Any]] = []

    def create(self, **request: Any) -> SimpleNamespace:
        self.requests.append(request)
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text=self.text),
            ],
            stop_reason=self.stop,
            model=request["model"],
            usage=SimpleNamespace(input_tokens=900, output_tokens=300, cache_read_input_tokens=0),
        )


class FakeBackTranslator:
    system_id = "fake-bt"

    def __init__(self, table: dict[str, str], langs: Sequence[str] = ("sw",)) -> None:
        self.table, self.langs = table, set(langs)
        self.calls: list[list[str]] = []

    def supports(self, lang: str) -> bool:
        return lang in self.langs

    def to_english(self, texts: Sequence[str], lang: str) -> list[str]:
        self.calls.append(list(texts))
        return [self.table.get(t, "") for t in texts]

    def describe(self) -> dict[str, Any]:
        return {"system_id": self.system_id}


def draft_row(
    target: str,
    english: str,
    lexemes: list[str],
    distractors: list[str],
    confidence: float = 0.9,
) -> dict[str, Any]:
    return {
        "target": target,
        "english": english,
        "lexemes": lexemes,
        "distractors": distractors,
        "confidence": confidence,
    }


DISTRACTORS = ["sw.ndiyo", "sw.hapana", "sw.nzuri"]
TARGETS = "sw.asante,sw.habari,sw.kwaheri"
DRAFTS = [
    draft_row("Asante", "thank you", ["sw.asante"], DISTRACTORS),
    draft_row(f"Asante {PLACEHOLDER}", "thank you friend", ["sw.asante"], DISTRACTORS),
    draft_row("Habari", "hello", ["sw.habari"], DISTRACTORS, 0.3),
    draft_row("Kwaheri", "goodbye", ["sw.kwaheri"], DISTRACTORS, 0.95),
    # the fixture already has this exercise (sw.u01.l01.i07)
    draft_row("Asante sana", "thank you very much", ["sw.asante_sana", "sw.asante"], DISTRACTORS),
]
# Kwaheri's back-translation is wrong on purpose (chrF++ far below the threshold).
BT = FakeBackTranslator(
    {
        "Asante": "Thank you",
        f"Asante {PLACEHOLDER}": "thank you friend",
        "Habari": "Hello",
        "Kwaheri": "thank you so much",
        "Asante sana": "Thank you very much",
    }
)


def reply(rows: list[dict[str, Any]]) -> str:
    return json.dumps({"drafts": rows}, ensure_ascii=False)


def cli(
    content: Path,
    tmp_path: Path,
    fake: FakeMessages,
    *extra: str,
    bt: FakeBackTranslator = BT,
    lang: str = "sw",
    lesson: str = "sw.u01.l01",
    type_: str = "choose_meaning",
    lexemes: str = TARGETS,
) -> int:
    return main(
        [
            "--config", str(CONFIG), "--lang", lang, "--lesson", lesson, "--type", type_,
            "--lexemes", lexemes, "--n", "5", "--content", str(content),
            "--records", str(tmp_path / "records"), "--run-id", RUN_ID,
            "--cache-dir", str(tmp_path / "cache"), *extra,
        ],
        client=SimpleNamespace(messages=fake),
        backtranslator=bt,
    )  # fmt: skip


def snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()
    }


def lesson_items(content: Path, unit: str, lesson_id: str) -> list[dict[str, Any]]:
    data = json.loads((content / unit).read_text(encoding="utf-8"))
    lesson = next(les for les in data["lessons"] if les["id"] == lesson_id)
    items: list[dict[str, Any]] = lesson["items"]
    return items


# ── retrieval and refusals ────────────────────────────────────────────────────────────────


def test_retrieval_uses_verified_entries_and_items_only(content: Path) -> None:
    lexicon = content / "lexicon" / "sw.jsonl"
    rows = [json.loads(line) for line in lexicon.read_text("utf-8").splitlines() if line.strip()]
    for row in rows:
        if row["id"] == "sw.vitunguu":
            row["trust"] = "pending_review"
            row.pop("reviewed_by", None)
    lexicon.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    tree = load_tree(content)
    spec = Spec("sw", "sw.u02.l01", "choose_meaning", ("sw.tatu",), 3)
    got = retrieve(spec, tree)
    ids = {x.id for x in got.glossary}
    assert "sw.vitunguu" not in ids and "sw.vitunguu" not in {x.id for x in got.verified}
    assert all(x.trust == "verified" and x.lang == "sw" for x in got.glossary)
    assert got.glossary[0].id == "sw.tatu"  # targets first
    assert got.examples and all(e["trust"] == "verified" for e in got.examples)
    assert all(e["type"] == "choose_meaning" for e in got.examples)
    # sw.u02.l01.i01 (choose_meaning, sw.tatu) is pending_review in the fixture: never an example
    assert "sw.u02.l01.i01" not in got.retrieved_ids
    assert len(got.examples) <= 5


def test_refuses_kikuyu(content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeMessages(reply([]))
    code = cli(content, tmp_path, fake, lang="ki", lesson="ki.u01.l01", lexemes="ki.ni_wega")
    assert code == 2 and not fake.requests
    assert "--lang ki is refused" in capsys.readouterr().err


def test_refuses_unverified_or_foreign_targets(content: Path) -> None:
    lexicon = content / "lexicon" / "sw.jsonl"
    text = lexicon.read_text("utf-8").replace(
        '"id": "sw.asante_sana", "lang": "sw", "text": "Asante sana", "gloss_en": "thank you very '
        'much", "pos": "phrase", "dialect": "standard", "register": "neutral", "trust": "verified"',
        '"id": "sw.asante_sana", "lang": "sw", "text": "Asante sana", "gloss_en": "thank you very '
        'much", "pos": "phrase", "dialect": "standard", "register": "neutral", '
        '"trust": "pending_review"',
    )
    assert '"trust": "pending_review"' in text
    lexicon.write_text(text, "utf-8")
    tree = load_tree(content)
    with pytest.raises(
        SpecError, match=re.escape("sw.asante_sana is pending_review, not verified")
    ):
        check_spec(Spec("sw", "sw.u01.l01", "choose_meaning", ("sw.asante_sana",), 2), tree, {}, 20)
    with pytest.raises(SpecError, match=re.escape("kln-nandi.chamgei is kln-nandi, not sw")):
        check_spec(
            Spec("sw", "sw.u01.l01", "choose_meaning", ("kln-nandi.chamgei",), 2), tree, {}, 20
        )
    with pytest.raises(SpecError, match=re.escape("sw.nope is not in the lexicon")):
        check_spec(Spec("sw", "sw.u01.l01", "choose_meaning", ("sw.nope",), 2), tree, {}, 20)
    with pytest.raises(SpecError, match="not a sw lesson"):
        check_spec(Spec("sw", "ki.u01.l01", "choose_meaning", ("sw.asante",), 2), tree, {}, 20)


@pytest.mark.parametrize("kind", ["listen_type", "match_pairs"])
def test_other_types_are_not_supported_yet(content: Path, kind: str) -> None:
    tree = load_tree(content)
    with pytest.raises(SpecError, match=f"{kind} is not supported yet"):
        check_spec(Spec("sw", "sw.u01.l01", kind, ("sw.asante",), 2), tree, {}, 20)


# ── checks ────────────────────────────────────────────────────────────────────────────────


def outcomes(
    content: Path,
    rows: list[dict[str, Any]],
    bt: FakeBackTranslator | None = BT,
    bt_unavailable_ok: frozenset[str] = frozenset(),
) -> Any:
    tree = load_tree(content)
    spec = Spec("sw", "sw.u01.l01", "choose_meaning", tuple(TARGETS.split(",")), len(rows))
    drafts = parse_drafts(reply(rows))
    return run_checks(
        drafts,
        spec,
        retrieve(spec, tree),
        thresholds=Thresholds(),
        backtranslator=bt,
        audio=True,
        bt_unavailable_ok=bt_unavailable_ok,
        seed=13,
        run_id=RUN_ID,
    )


def test_each_check_passes_or_fails_as_specified(content: Path) -> None:
    ok, unknown, unsure, mistranslated, duplicate = outcomes(content, DRAFTS)
    assert ok.accepted and ok.reasons == []
    assert ok.scores["coverage"] == 1.0 and ok.scores["confidence"] == 0.9
    assert ok.scores["backtranslation_chrf"] is not None and ok.scores["backtranslation_chrf"] > 90
    assert all(c["passed"] for c in ok.checks.values())

    assert not unknown.accepted
    assert unknown.reasons == [f"word not in lexicon: {PLACEHOLDER}"]
    assert unknown.checks["lexicon_coverage"] == {
        "passed": False,
        "value": 0.5,
        "unknown": [PLACEHOLDER],
    }

    assert unsure.reasons == ["confidence 0.3 < 0.7"]

    assert not mistranslated.accepted
    assert len(mistranslated.reasons) == 1 and "back-translation chrF++" in mistranslated.reasons[0]
    assert mistranslated.checks["back_translation"]["text"] == "thank you so much"

    assert duplicate.reasons == ["duplicates sw.u01.l01.i07"]


def test_a_draft_repeating_an_earlier_one_is_rejected(content: Path) -> None:
    first, again = outcomes(content, [DRAFTS[0], DRAFTS[0]])
    assert first.accepted and again.reasons == ["duplicates draft 0 of this run"]


def test_back_translation_unavailable_is_a_failed_check(content: Path) -> None:
    (ok,) = outcomes(content, DRAFTS[:1], bt=FakeBackTranslator({}, langs=()))
    assert not ok.accepted
    assert ok.reasons == ["back-translation unavailable for sw"]
    assert ok.scores["backtranslation_chrf"] is None
    assert ok.checks["back_translation"] == {"passed": False, "status": "unavailable"}


def test_back_translation_unavailable_can_go_to_a_lead(content: Path) -> None:
    """Owner 2026-11-23 (Nandi): recorded as unavailable, not passed; a lead must approve."""
    (o,) = outcomes(content, DRAFTS[:1], bt=FakeBackTranslator({}, langs=()),
                    bt_unavailable_ok=frozenset({"sw"}))  # fmt: skip
    assert o.accepted and o.reasons == [] and o.needs_lead
    assert o.checks["back_translation"] == {"passed": None, "status": "unavailable"}
    (item,) = finalize([o], lesson_id="sw.u01.l01", run_id=RUN_ID, provenance_base={}, taken=set())
    assert item["provenance"]["needs_lead"] is True and item["trust"] == "pending_review"


def test_distractors_must_be_verified_lexemes(content: Path) -> None:
    rows = [draft_row("Asante", "thank you", ["sw.asante"], ["sw.zz"])]
    (o,) = outcomes(content, rows)
    assert "distractor sw.zz is not a verified sw entry" in o.reasons
    assert "no usable distractors (need at least one verified lexeme)" in o.reasons
    rows = [draft_row("Asante", "thank you", ["sw.asante"], ["sw.asante"])]
    (o,) = outcomes(content, rows)
    assert "distractor sw.asante is one of the item's own lexemes" in o.reasons
    rows = [draft_row("Asante", "thank you", ["sw.karibu"], DISTRACTORS[:1])]
    (o,) = outcomes(content, rows)
    assert "lexeme sw.karibu does not occur in the target text" in o.reasons
    assert "uses none of the target lexemes" in o.reasons


def test_choose_meaning_options_are_the_answer_plus_verified_glosses(content: Path) -> None:
    (o,) = outcomes(content, DRAFTS[:1])
    assert o.item["prompt"] == {"text": "Asante", "audio": True}
    options = o.item["answer"]["options"]
    assert options[o.item["answer"]["correct"]] == "thank you"
    glosses = {x.gloss_en for x in load_tree(content).verified("sw")}
    assert set(options) - {"thank you"} <= glosses and len(options) == 4


def test_nfc_and_charset() -> None:
    decomposed = "Nĩ wega"  # "Nĩ wega" typed as i + combining tilde
    assert nfc(decomposed) == "Nĩ wega" and nfc(decomposed) != decomposed
    assert bad_characters(nfc(decomposed), "ki") == []
    assert bad_characters(decomposed, "ki") == ["̃"]  # an un-normalised mark is refused
    assert bad_characters("Nĩ wega", "sw") == ["ĩ"]  # no tilde vowels in Kiswahili
    assert bad_characters("moja 2", "sw") == ["2"]  # numbers are words
    assert bad_characters("Kongoi missing!", "kln-nandi") == []
    assert set(CHARSETS) == {"sw", "ki", "kln-nandi"}
    assert bad_characters("x", "sheng") == ["x"]  # a language without a set allows nothing


def test_nfc_happens_before_the_checks(content: Path) -> None:
    """A decomposed ĩ (i + U+0303) is normalised, then passes coverage and the ki charset. (The
    CLI refuses ki today; the checks themselves are language-agnostic.)"""
    tree = load_tree(content)  # the fixture copy still has verified Gĩkũyũ
    spec = Spec("ki", "ki.u01.l01", "choose_meaning", ("ki.ni_wega",), 1)
    rows = [draft_row("Ni\u0303 wega", "thank you", ["ki.ni_wega"], ["ki.wi_mwega"])]
    (o,) = run_checks(
        parse_drafts(reply(rows)),
        spec,
        retrieve(spec, tree),
        thresholds=Thresholds(),
        backtranslator=FakeBackTranslator({"Nĩ wega": "Thank you"}, langs=("ki",)),
        audio=False,
        seed=13,
        run_id=RUN_ID,
    )
    assert o.checks["characters"]["passed"] and o.checks["lexicon_coverage"]["passed"]
    assert o.draft.target == "Nĩ wega" and o.item is not None
    assert o.item["prompt"]["text"] == "Nĩ wega"
    assert coverage("Nĩ wega", tree.verified("ki")) == (1.0, [])


def test_parse_drafts_handles_fences_and_malformed_rows() -> None:
    drafts = parse_drafts('```json\n{"drafts": [{"target": "", "confidence": "high"}]}\n```')
    assert drafts[0].problems == [
        "malformed draft: no target text",
        "malformed draft: no English meaning",
        "malformed draft: lexemes is not a list of ids",
        "malformed draft: distractors is not a list of ids",
        "malformed draft: no numeric confidence",
    ]
    with pytest.raises(DraftError, match="no JSON object"):
        parse_drafts("I can't help with that.")


# ── export ────────────────────────────────────────────────────────────────────────────────


def test_append_keeps_existing_items(content: Path) -> None:
    path = content / "sw" / "unit-01-greetings.json"
    before = path.read_text("utf-8")
    old = lesson_items(content, "sw/unit-01-greetings.json", "sw.u01.l01")
    other = lesson_items(content, "sw/unit-01-greetings.json", "sw.u01.l02")
    new = {
        "id": item_id("sw.u01.l01", RUN_ID, 1),
        "type": "choose_meaning",
        "trust": "pending_review",
    }
    append_items(path, "sw.u01.l01", [new])
    items = lesson_items(content, "sw/unit-01-greetings.json", "sw.u01.l01")
    assert items[: len(old)] == old and items[len(old) :] == [new]
    assert lesson_items(content, "sw/unit-01-greetings.json", "sw.u01.l02") == other
    after = path.read_text("utf-8")
    # Only additions: everything before the lesson's last item is byte-identical.
    cut = before.index('"id": "sw.u01.l01.i09"')
    assert after[:cut] == before[:cut]
    assert item_id("sw.u01.l01", RUN_ID, 1) == "sw.u01.l01.gabc123.01"


# ── CLI end to end ───────────────────────────────────────────────────────────────────────


def test_cli_end_to_end(content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeMessages(reply(DRAFTS))
    old = lesson_items(content, "sw/unit-01-greetings.json", "sw.u01.l01")
    before = snapshot(content)
    assert cli(content, tmp_path, fake) == 0
    out = capsys.readouterr().out
    assert "1 of 5 drafts accepted for sw.u01.l01" in out
    assert len(fake.requests) == 1 and "temperature" not in fake.requests[0]
    prompt = fake.requests[0]["messages"][0]["content"]
    assert "sw.asante: “Asante” = “thank you”" in prompt
    assert '"text": "Asante sana"' in prompt  # sw.u01.l01.i07, a verified example

    items = lesson_items(content, "sw/unit-01-greetings.json", "sw.u01.l01")
    assert items[: len(old)] == old
    (new,) = items[len(old) :]
    assert re.fullmatch(r"sw\.u01\.l01\.gabc123\.01", new["id"])
    assert new["trust"] == "pending_review" and "reviewed_by" not in new
    assert new["lexemes"] == ["sw.asante"]
    prov = new["provenance"]
    assert prov["source"] == "gen" and prov["system_id"] == "llm-rag-gen"
    assert prov["model"] == "claude-opus-5-5" and prov["run_id"] == RUN_ID and prov["seed"] == 13
    assert re.fullmatch(r"[0-9a-f]{64}", prov["prompt_template_sha256"])
    assert set(prov["scores"]) == {"coverage", "backtranslation_chrf", "confidence"}
    assert prov["retrieved_ids"][:3] == ["sw.asante", "sw.habari", "sw.kwaheri"]
    assert all(c["passed"] for c in prov["checks"].values())

    changed = {k for k, v in snapshot(content).items() if before.get(k) != v}
    assert changed == {"sw/unit-01-greetings.json"}

    lines = [
        json.loads(x)
        for x in (tmp_path / "records" / f"{RUN_ID}.jsonl").read_text("utf-8").splitlines()
    ]
    assert lines[0]["kind"] == "run" and lines[0]["accepted"] == 1 and lines[0]["rejected"] == 4
    assert lines[0]["drafter"]["cost"]["api_calls"] == 1
    drafts = lines[1:]
    assert [d["status"] for d in drafts] == ["accepted"] + ["rejected"] * 4
    assert drafts[0]["item_id"] == new["id"]
    assert all(d["reasons"] for d in drafts[1:]) and all("scores" in d for d in drafts)

    # A run id is used once: replaying it is refused before anything is written.
    after = snapshot(content)
    assert cli(content, tmp_path, fake) == 2
    assert snapshot(content) == after


def test_cli_output_matches_golden_file(content: Path, tmp_path: Path) -> None:
    """The golden unit file is what scripts/tests validates against the content schema."""
    assert cli(content, tmp_path, FakeMessages(reply(DRAFTS))) == 0
    produced = (content / "sw" / "unit-01-greetings.json").read_text("utf-8")
    if os.environ.get("TAMKA_UPDATE_GOLDEN"):
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(produced, "utf-8")
    assert produced == GOLDEN.read_text("utf-8"), "rerun with TAMKA_UPDATE_GOLDEN=1"


def test_dry_run_writes_nothing(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = snapshot(content)
    assert cli(content, tmp_path, FakeMessages(reply(DRAFTS)), "--dry-run") == 0
    assert snapshot(content) == before
    assert not (tmp_path / "records").exists()
    out = capsys.readouterr().out
    assert "dry run: nothing written" in out and "word not in lexicon" in out


def test_cost_cap_is_respected(
    content: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GEN_MAX_COST_USD", "0.001")
    fake = FakeMessages(reply(DRAFTS))
    before = snapshot(content)
    assert cli(content, tmp_path, fake) == 2
    assert not fake.requests and snapshot(content) == before
    assert "GEN_MAX_COST_USD" in capsys.readouterr().err


def test_cached_reply_costs_nothing(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeMessages(reply(DRAFTS))
    assert cli(content, tmp_path, fake, "--dry-run") == 0
    assert cli(content, tmp_path, fake, "--dry-run") == 0
    assert len(fake.requests) == 1
    assert "0 API calls, 1 cache hits" in capsys.readouterr().out


def test_never_on_pull_request(
    content: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    fake = FakeMessages(reply(DRAFTS))
    assert cli(content, tmp_path, fake) == 2 and not fake.requests
    assert "pull_request" in capsys.readouterr().err


def test_refusal_and_truncation_write_nothing(content: Path, tmp_path: Path) -> None:
    before = snapshot(content)
    assert cli(content, tmp_path, FakeMessages("", stop="refusal")) == 2
    assert snapshot(content) == before and not (tmp_path / "records").exists()


def test_choose_target_options_are_verified_texts(content: Path, tmp_path: Path) -> None:
    row = draft_row("Asante sana", "thank you very much", ["sw.asante_sana"], DISTRACTORS)
    fake = FakeMessages(reply([row]))
    assert cli(content, tmp_path, fake, type_="choose_target", lexemes="sw.asante_sana") == 0
    (new,) = lesson_items(content, "sw/unit-01-greetings.json", "sw.u01.l01")[-1:]
    assert new["type"] == "choose_target" and new["prompt"] == {"text_en": "thank you very much"}
    texts = {x.text for x in load_tree(content).verified("sw")}
    assert set(new["answer"]["options"]) <= texts
    assert new["answer"]["options"][new["answer"]["correct"]] == "Asante sana"


def test_nandi_drafts_are_not_rejected_for_missing_back_translation(
    content: Path, tmp_path: Path
) -> None:
    rows = [draft_row("Kongoi missing", "thank you very much", ["kln-nandi.kongoi_missing"],
                      ["kln-nandi.chamgei", "kln-nandi.saisere"])]  # fmt: skip
    fake = FakeMessages(reply(rows))
    code = cli(
        content, tmp_path, fake, bt=FakeBackTranslator({}), lang="kln-nandi",
        lesson="kln-nandi.u01.l01", lexemes="kln-nandi.kongoi_missing",
    )  # fmt: skip
    assert code == 0
    (line,) = [
        json.loads(x)
        for x in (tmp_path / "records" / f"{RUN_ID}.jsonl").read_text("utf-8").splitlines()
        if '"kind": "draft"' in x
    ]
    assert line["status"] == "rejected"  # only because it repeats an existing item
    assert line["reasons"] == ["duplicates kln-nandi.u01.l02.i02"]
    assert line["checks"]["back_translation"] == {"passed": None, "status": "unavailable"}
    assert "prompt" in line["item"] and "audio" not in line["item"]["prompt"]
