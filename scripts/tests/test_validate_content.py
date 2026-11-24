"""Fixture tests for scripts/validate_content.py (M0-05)."""

from __future__ import annotations

import json
import shutil
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import REAL_CONTENT
from validate_content import main, validate

UNIT = Path("ki/unit-01-greetings.json")
LEXICON = Path("lexicon/ki.jsonl")


def edit_unit(root: Path, fn: Callable[[dict[str, Any]], None]) -> None:
    path = root / UNIT
    unit = json.loads(path.read_text(encoding="utf-8"))
    fn(unit)
    path.write_text(json.dumps(unit, ensure_ascii=False, indent=2), encoding="utf-8")


def edit_lexicon(root: Path, fn: Callable[[list[dict[str, Any]]], None]) -> None:
    path = root / LEXICON
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    fn(rows)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )


def first_item(unit: dict[str, Any]) -> dict[str, Any]:
    item: dict[str, Any] = unit["lessons"][0]["items"][0]
    return item


def assert_error(root: Path, *fragments: str) -> None:
    report = validate(root)
    assert not report.ok, "expected validation errors"
    assert any(all(f in e for f in fragments) for e in report.errors), report.errors


def test_valid_fixture_passes(content_tree: Path) -> None:
    report = validate(content_tree)
    assert report.errors == []
    assert report.warnings == []
    assert (report.lexemes, report.units, report.lessons, report.items) == (2, 1, 1, 2)


def test_real_content_passes() -> None:
    report = validate(REAL_CONTENT)
    assert report.errors == [], "\n".join(report.errors)


def test_main_exit_codes(content_tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(content_tree)]) == 0
    assert "0 errors" in capsys.readouterr().out
    edit_unit(content_tree, lambda u: first_item(u).update(lexemes=[]))
    assert main([str(content_tree)]) == 1
    out = capsys.readouterr().out
    assert "ERROR ki/unit-01-greetings.json: ki.u01.l01.i01: item has no lexemes" in out


def test_non_nfc_string_in_unit(content_tree: Path) -> None:
    nfd = unicodedata.normalize("NFD", "Wĩ mwega?")
    assert nfd != "Wĩ mwega?"
    edit_unit(content_tree, lambda u: first_item(u)["prompt"].update(text=nfd))
    assert_error(content_tree, "ki/unit-01-greetings.json", "lessons[0].items[0].prompt.text", "not NFC")


def test_non_nfc_string_in_lexicon(content_tree: Path) -> None:
    def make_nfd(rows: list[dict[str, Any]]) -> None:
        rows[1]["text"] = unicodedata.normalize("NFD", rows[1]["text"])

    edit_lexicon(content_tree, make_nfd)
    assert_error(content_tree, "lexicon/ki.jsonl:2", "ki.ni_wega", "text is not NFC")


def test_source_forms_validate_and_must_be_nfc(content_tree: Path) -> None:
    """`form_short` and `variants` (forms a source such as Hollis 1909 gives) are optional,
    content-only fields; like every string they must be NFC."""
    edit_lexicon(content_tree, lambda rows: rows[1].update(form_short="Nĩ", variants=["Ni wega"]))
    assert validate(content_tree).errors == []

    edit_lexicon(content_tree, lambda rows: rows[1].update(variants=[]))
    assert_error(content_tree, "ki.ni_wega", "schema: variants")

    nfd = unicodedata.normalize("NFD", "Nĩ")
    edit_lexicon(content_tree, lambda rows: rows[1].update(variants=[nfd]))
    assert_error(content_tree, "ki.ni_wega", "variants[0] is not NFC")


def test_owner_verification_record_validates(content_tree: Path) -> None:
    """`verification` (written by `python -m tamka_ml.units verify`, docs/07 → Owner verification
    file) is an optional, content-only record with a fixed shape."""
    record = {"decision": "verified", "by": "owner", "role": "ki lead",
              "via": "content/verify/ki-words.yaml", "date": "2026-11-24",
              "corrected_from": {"gloss_en": "thanks"}}  # fmt: skip
    edit_lexicon(content_tree, lambda rows: rows[1].update(verification=record))
    assert validate(content_tree).errors == []

    bad = {**record, "decision": "ok"}
    edit_lexicon(content_tree, lambda rows: rows[1].update(verification=bad))
    assert_error(content_tree, "ki.ni_wega", "schema: verification")


def test_homographs_are_allowed(content_tree: Path) -> None:
    """Two words spelt the same (e.g. Nandi `ui` "hard" and `ui` "go") are different lexemes:
    ids must differ, texts may not."""

    def homograph(rows: list[dict[str, Any]]) -> None:
        rows.append({**rows[1], "id": "ki.ni_wega_2", "gloss_en": "another meaning"})

    edit_lexicon(content_tree, homograph)
    report = validate(content_tree)
    assert report.errors == []
    assert report.lexemes == 3


def test_duplicate_item_id(content_tree: Path) -> None:
    def dup(unit: dict[str, Any]) -> None:
        items = unit["lessons"][0]["items"]
        items[1]["id"] = items[0]["id"]

    edit_unit(content_tree, dup)
    assert_error(content_tree, "ki.u01.l01.i01", "duplicate item id")


def test_duplicate_lesson_id_across_units(content_tree: Path) -> None:
    shutil.copy(content_tree / UNIT, content_tree / "ki" / "unit-02-copy.json")
    assert_error(content_tree, "unit-02-copy.json: ki.u01", "duplicate unit id")
    assert_error(content_tree, "ki.u01.l01", "duplicate lesson id")


def test_duplicate_lexeme_id_across_files(content_tree: Path) -> None:
    shutil.copy(content_tree / LEXICON, content_tree / "lexicon" / "ki-extra.jsonl")
    assert_error(content_tree, "lexicon/ki.jsonl:1", "ki.wi_mwega", "duplicate lexeme id")


def test_item_with_empty_lexemes(content_tree: Path) -> None:
    edit_unit(content_tree, lambda u: first_item(u).update(lexemes=[]))
    assert_error(content_tree, "ki.u01.l01.i01", "item has no lexemes")


def test_lexeme_with_empty_gloss(content_tree: Path) -> None:
    edit_lexicon(content_tree, lambda rows: rows[1].update(gloss_en=""))
    assert_error(content_tree, "lexicon/ki.jsonl:2: ki.ni_wega: gloss_en is empty")


def test_lexeme_with_whitespace_gloss(content_tree: Path) -> None:
    edit_lexicon(content_tree, lambda rows: rows[1].update(gloss_en="   "))
    assert_error(content_tree, "lexicon/ki.jsonl:2: ki.ni_wega: gloss_en is empty")


def test_unknown_lexeme_ref(content_tree: Path) -> None:
    edit_unit(content_tree, lambda u: first_item(u).update(lexemes=["ki.does_not_exist"]))
    assert_error(content_tree, "ki.u01.l01.i01", "unknown lexeme ki.does_not_exist")


def test_verified_without_reviewed_by(content_tree: Path) -> None:
    edit_unit(content_tree, lambda u: first_item(u).update(trust="verified"))
    assert_error(content_tree, "ki.u01.l01.i01", "verified", "reviewed_by")


def test_verified_lexeme_without_reviewed_by(content_tree: Path) -> None:
    def verify_first(rows: list[dict[str, Any]]) -> None:
        rows[0]["trust"] = "verified"
        rows[0].pop("reviewed_by", None)

    edit_lexicon(content_tree, verify_first)
    assert_error(content_tree, "lexicon/ki.jsonl:1", "verified", "reviewed_by")


def test_correct_index_out_of_range(content_tree: Path) -> None:
    edit_unit(content_tree, lambda u: first_item(u)["answer"].update(correct=9))
    assert_error(content_tree, "ki.u01.l01.i01", "out of range")


def test_schema_violation_reports_path(content_tree: Path) -> None:
    edit_unit(content_tree, lambda u: first_item(u).update(type="not_a_type"))
    assert_error(content_tree, "schema: lessons[0].items[0].type")


def test_invalid_json_unit(content_tree: Path) -> None:
    (content_tree / UNIT).write_text('{"id": "ki.u01",\n  "lang": }\n', encoding="utf-8")
    assert_error(content_tree, "ki/unit-01-greetings.json:2:", "invalid JSON")


def test_invalid_jsonl_line(content_tree: Path) -> None:
    with (content_tree / LEXICON).open("a", encoding="utf-8") as f:
        f.write("{not json\n")
    assert_error(content_tree, "lexicon/ki.jsonl:3:", "invalid JSON")


def test_missing_schema_dir(content_tree: Path) -> None:
    shutil.rmtree(content_tree / "schema")
    report = validate(content_tree)
    assert len(report.errors) == 1
    assert "schema directory not found" in report.errors[0]


def test_nandi_audio_is_warning_only(content_tree: Path) -> None:
    nandi = content_tree / "kln-nandi"
    nandi.mkdir()
    lex = json.loads((REAL_CONTENT / "lexicon" / "kln-nandi.jsonl").read_text("utf-8").splitlines()[0])
    with (content_tree / "lexicon" / "kln-nandi.jsonl").open("w", encoding="utf-8") as f:
        f.write(json.dumps(lex, ensure_ascii=False) + "\n")
    unit = {
        "id": "kln-nandi.u01",
        "lang": "kln-nandi",
        "position": 1,
        "title": "Greetings",
        "lessons": [
            {
                "id": "kln-nandi.u01.l01",
                "position": 1,
                "title": "Hello",
                "items": [
                    {
                        "id": "kln-nandi.u01.l01.i01",
                        "type": "listen_type",
                        "lexemes": [lex["id"]],
                        "prompt": {"audio": True},
                        "answer": {"accepted": [lex["text"]]},
                        "trust": "pending_review",
                    }
                ],
            }
        ],
    }
    (nandi / "unit-01-greetings.json").write_text(json.dumps(unit, ensure_ascii=False), "utf-8")
    report = validate(content_tree)
    assert report.ok, report.errors
    assert any("kln-nandi.u01.l01.i01" in w and "native recording" in w for w in report.warnings)


# ── generated drafts (M8-01) ─────────────────────────────────────────────────────────────
# ml/tests/test_generate.py keeps this golden file equal to the generation CLI's real output (a
# fake LLM on the API's frozen fixture content), so this checks what the CLI writes.
REPO = Path(__file__).resolve().parents[2]
GENERATED = REPO / "ml" / "tests" / "fixtures" / "generated" / "sw" / "unit-01-greetings.json"
API_FIXTURE = REPO / "apps" / "api" / "tests" / "fixtures" / "content"
GEN_UNIT = Path("sw/unit-01-greetings.json")


@pytest.fixture
def generated_tree(tmp_path: Path) -> Path:
    root = tmp_path / "content"
    shutil.copytree(API_FIXTURE, root, ignore=shutil.ignore_patterns("schema"))
    shutil.copytree(REAL_CONTENT / "schema", root / "schema")
    shutil.copy(GENERATED, root / GEN_UNIT)
    return root


def generated_item(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    unit = json.loads((root / GEN_UNIT).read_text(encoding="utf-8"))
    item = unit["lessons"][0]["items"][-1]
    assert ".g" in item["id"]
    return unit, item


def save(root: Path, unit: dict[str, Any]) -> None:
    (root / GEN_UNIT).write_text(json.dumps(unit, ensure_ascii=False, indent=2), "utf-8")


def test_generated_drafts_validate(generated_tree: Path) -> None:
    report = validate(generated_tree)
    assert report.ok, report.errors
    _, item = generated_item(generated_tree)
    assert item["trust"] == "pending_review" and item["provenance"]["source"] == "gen"


# M8-06: sentence-mode drafts (ml/tests/test_generate_sentence.py keeps this golden file equal to
# the CLI's `--mode sentence` output on the same fixture content).
GENERATED_SENTENCES = GENERATED.parent / "unit-02-market.json"


def test_generated_sentence_drafts_validate(generated_tree: Path) -> None:
    shutil.copy(GENERATED_SENTENCES, generated_tree / "sw" / "unit-02-market.json")
    report = validate(generated_tree)
    assert report.ok, report.errors
    unit = json.loads(GENERATED_SENTENCES.read_text(encoding="utf-8"))
    items = [i for les in unit["lessons"] for i in les["items"] if ".g" in i["id"]]
    assert items and all(i["provenance"]["mode"] == "sentence" for i in items)
    unit["lessons"][1]["items"][-1]["provenance"]["mode"] = "poem"
    (generated_tree / "sw" / "unit-02-market.json").write_text(
        json.dumps(unit, ensure_ascii=False, indent=2), "utf-8"
    )
    assert any("schema" in e for e in validate(generated_tree).errors)


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda i: i.pop("provenance"), "generated item id needs provenance.source 'gen'"),
        (lambda i: i["provenance"].update(run_id="2026-11-23T1200Z-ffffff"), "does not end in"),
        (lambda i: i.update(id=i["id"].split(".g")[0] + ".i99"), "needs a generated id"),
        (lambda i: i["provenance"].pop("prompt_template_sha256"), "prompt_template_sha256"),
        (lambda i: i["provenance"].update(source="robot"), "schema: lessons[0].items[9]"),
    ],
)
def test_generated_provenance_rules(
    generated_tree: Path, edit: Callable[[dict[str, Any]], Any], message: str
) -> None:
    unit, item = generated_item(generated_tree)
    edit(item)
    save(generated_tree, unit)
    report = validate(generated_tree)
    assert any(message in e for e in report.errors), report.errors


# P3: AI candidate words (python -m tamka_ml.candidates). The row's text is the fixture's own.
CANDIDATE_PROVENANCE = {"source": "ai-candidate", "run_id": "2026-11-24T1200Z-abc123"}


def test_candidate_word_with_provenance_passes(content_tree: Path) -> None:
    edit_lexicon(
        content_tree,
        lambda rows: rows[1].update(sources=["ai-candidate"], provenance=CANDIDATE_PROVENANCE),
    )
    assert validate(content_tree).errors == []


def test_candidate_word_needs_provenance(content_tree: Path) -> None:
    edit_lexicon(content_tree, lambda rows: rows[1].update(sources=["ai-candidate"]))
    assert_error(content_tree, "ki.ni_wega", "needs provenance.source 'ai-candidate'")


def test_candidate_provenance_needs_the_source(content_tree: Path) -> None:
    edit_lexicon(content_tree, lambda rows: rows[1].update(provenance=CANDIDATE_PROVENANCE))
    assert_error(content_tree, "ki.ni_wega", "needs 'ai-candidate' in sources")


def test_candidate_word_needs_a_run_id(content_tree: Path) -> None:
    edit_lexicon(
        content_tree,
        lambda rows: rows[1].update(sources=["ai-candidate"], provenance={"source": "ai-candidate"}),
    )
    assert_error(content_tree, "ki.ni_wega", "needs provenance.run_id")


def test_lexeme_provenance_must_be_an_object_with_a_source(content_tree: Path) -> None:
    edit_lexicon(content_tree, lambda rows: rows[1].update(provenance={"model": "x"}))
    assert_error(content_tree, "ki.ni_wega", "source")


def test_nandi_candidate_needs_lead(content_tree: Path) -> None:
    def nandi(rows: list[dict[str, Any]]) -> None:
        # The fixture row moved to kln-nandi (id, lang and dialect only; no new text).
        rows.append(
            {
                **rows[1],
                "id": "kln-nandi.placeholder",
                "lang": "kln-nandi",
                "dialect": "nandi",
                "sources": ["ai-candidate"],
                "provenance": CANDIDATE_PROVENANCE,
            }
        )

    edit_lexicon(content_tree, nandi)
    assert_error(content_tree, "kln-nandi.placeholder", "needs provenance.needs_lead: true")


# ── P4: template items (python -m tamka_ml.units) ────────────────────────────────────────────
# ml/tests/test_units.py keeps this golden unit equal to the builder's real output on the API's
# fixture content plus the Hollis lines in ml/tests/fixtures/units (verified for the test only).
TEMPLATE_UNIT = REPO / "ml" / "tests" / "fixtures" / "units" / "kln-nandi" / "unit-06-family.json"
HOLLIS_LINES = REPO / "ml" / "tests" / "fixtures" / "units" / "kln-nandi-hollis.jsonl"


@pytest.fixture
def template_tree(generated_tree: Path) -> Path:
    lexicon = generated_tree / "lexicon" / "kln-nandi.jsonl"
    text = lexicon.read_text(encoding="utf-8").rstrip("\n") + "\n"
    lexicon.write_text(text + HOLLIS_LINES.read_text(encoding="utf-8"), "utf-8")
    shutil.copy(TEMPLATE_UNIT, generated_tree / "kln-nandi" / TEMPLATE_UNIT.name)
    return generated_tree


def template_item(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    unit = json.loads((root / "kln-nandi" / TEMPLATE_UNIT.name).read_text(encoding="utf-8"))
    return unit, unit["lessons"][0]["items"][0]


def test_template_items_validate(template_tree: Path) -> None:
    report = validate(template_tree)
    assert report.ok, report.errors
    _, item = template_item(template_tree)
    assert item["trust"] == "pending_review" and item["provenance"]["source"] == "template"


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda i: i["provenance"].update(lexeme_ids=["kln-nandi.chamgei"]), "lexeme_ids"),
        (lambda i: i["provenance"].pop("template"), "'template' is a required property"),
        (lambda i: i.update(id=i["id"][:-3] + "gabc123.01"), "needs provenance"),
    ],
)
def test_template_provenance_rules(
    template_tree: Path, edit: Callable[[dict[str, Any]], Any], message: str
) -> None:
    unit, item = template_item(template_tree)
    edit(item)
    (template_tree / "kln-nandi" / TEMPLATE_UNIT.name).write_text(
        json.dumps(unit, ensure_ascii=False, indent=2), "utf-8"
    )
    assert any(message in e for e in validate(template_tree).errors), validate(template_tree).errors
