"""Script builder (verified only, NFC, dedupe, eval-set exclusion) and the TSV loader."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

from tamka_voices import DEFAULT_CONTENT
from tamka_voices.content import TextTarget, is_verified
from tamka_voices.studio import SCRIPTS_DIR, StudioPaths
from tamka_voices.studio.build_script import FILE_NAME, build, item_texts, verified_lines
from tamka_voices.studio.scripts import HEADER, eval_exclusions, load_script, match_key
from tests.studio_helpers import make_paths, write_clean_eval


def _paths(tmp_path: Path) -> StudioPaths:
    return StudioPaths(scripts=tmp_path / "scripts", evals=tmp_path / "evals")


def test_builder_reads_verified_signed_entries_only(content_dir: Path) -> None:
    sw = {v.text for v in verified_lines(content_dir, "sw")}
    assert sw == {"Habari", "Habari yako?", "Habari yako"}
    for absent in ("Pending word", "Unsigned word", "Rejected text", "Thank you"):
        assert absent not in sw


def test_builder_dedupes_and_lists_every_source(content_dir: Path) -> None:
    lines = verified_lines(content_dir, "sw")
    habari = [v for v in lines if v.text == "Habari"]
    assert len(habari) == 1
    assert habari[0].sources == ["sw.habari", "sw.i1"]
    assert len({v.id for v in lines}) == len(lines)


def test_builder_output_is_nfc_with_stable_ids(content_dir: Path, tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    [result] = build(content_dir, paths, ["kln-nandi"])
    body = result.path.read_text("utf-8")
    assert unicodedata.is_normalized("NFC", body)
    assert "Fixture ĩ?" in body and "ĩ" not in body
    rows = [r.split("\t") for r in body.splitlines() if not r.startswith("#")]
    assert tuple(rows[0]) == HEADER
    for line_id, text, _gloss, _source in rows[1:]:
        assert line_id == TextTarget(lang="kln-nandi", text=text).id
    again = build(content_dir, paths, ["kln-nandi"])[0].path.read_text("utf-8")
    assert again == body


def test_item_texts_take_target_language_sides() -> None:
    item = {
        "type": "match_pairs",
        "answer": {"pairs": [["Habari", "hello"], ["Asante", "thank you"]]},
    }
    assert list(item_texts(item)) == [("Habari", "hello"), ("Asante", "thank you")]
    target = {
        "type": "choose_target",
        "prompt": {"text_en": "Thank you"},
        "answer": {"options": ["Karibu", "Asante"], "correct": 1},
    }
    assert list(item_texts(target)) == [("Karibu", ""), ("Asante", "Thank you")]


def test_placeholder_lines_are_kept_and_flagged(content_dir: Path, tmp_path: Path) -> None:
    lex = content_dir / "lexicon" / "sw.jsonl"
    entry = {
        "id": "sw.frame",
        "lang": "sw",
        "text": "Habari …",
        "trust": "verified",
        "reviewed_by": ["owner"],
    }
    lex.write_text(lex.read_text("utf-8") + json.dumps(entry, ensure_ascii=False) + "\n", "utf-8")
    [result] = build(content_dir, _paths(tmp_path), ["sw"])
    frame = next(v for v in result.written if v.text == "Habari …")
    assert frame.flags == ("placeholder",)
    script = load_script(tmp_path / "scripts", "sw", {})
    loaded = script.get(frame.id)
    assert loaded is not None and loaded.flags == ("placeholder",)


def test_eval_set_lines_are_left_out_of_the_build(content_dir: Path, tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    write_clean_eval(make_paths(tmp_path), ["chamgei!"])  # case and punctuation don't matter
    [result] = build(content_dir, paths, ["kln-nandi"])
    assert [v.text for v, _ in result.excluded] == ["Chamgei"]
    assert "Chamgei" not in result.path.read_text("utf-8")


def test_loader_marks_eval_set_lines_excluded(tmp_path: Path) -> None:
    paths = make_paths(tmp_path)
    assert eval_exclusions(paths.evals) == {}  # no clean set yet: nothing excluded
    write_clean_eval(paths, ["Chamgei"])
    # Only Nandi sets count, and only their clean split.
    other = paths.evals / "en-sw" / "clean.jsonl"
    other.parent.mkdir(parents=True)
    other.write_text(json.dumps({"id": "x", "src": "Habari", "refs": ["Habari"]}) + "\n")
    smoke = paths.evals / "sw-kln-nandi" / "smoke.jsonl"
    smoke.write_text(json.dumps({"id": "y", "src": "Asante sana", "refs": ["x"]}) + "\n")
    exclusions = eval_exclusions(paths.evals)
    assert set(exclusions) == {match_key("Chamgei"), match_key("Fixture source")}
    script = load_script(paths.scripts, "sw", exclusions)
    excluded = {line.id: line.excluded for line in script.lines if line.excluded}
    assert list(excluded) == ["sw-c"]
    assert "Nandi clean eval set" in (excluded["sw-c"] or "")
    assert [line.id for line in script.recordable] == ["sw-a", "sw-b"]


def test_loader_reports_bad_rows_and_keeps_good_ones(tmp_path: Path) -> None:
    body = (
        "# a comment\n"
        "id\ttext\tgloss_en\tsource\n"
        "ok-1\tHabari\thello\towner\n"
        "bad id\tHabari yako?\t\towner\n"
        "ok-2\tonly three\tcolumns\n"
        "ok-1\tAsante sana\t\towner\n"
        "ok-3\tHabari\t\towner\n"
        "ok-4\tpipe | here\t\towner\n"
        "ok-5\t  Asante   sana  \t\towner\n"
    )
    paths = make_paths(tmp_path, {"sw": body})
    script = load_script(paths.scripts, "sw", {})
    assert [(line.id, line.text) for line in script.lines] == [
        ("ok-1", "Habari"),
        ("ok-5", "Asante sana"),
    ]
    assert len(script.problems) == 5
    noheader = make_paths(tmp_path / "x", {"sw": "ok-1\tHabari\t\towner\n"})
    assert "header" in load_script(noheader.scripts, "sw", {}).problems[0]


def test_files_load_in_name_order(tmp_path: Path) -> None:
    paths = make_paths(tmp_path)
    (paths.scripts / "sw" / "10-owner-mine.tsv").write_text(
        "id\ttext\tgloss_en\tsource\nown-1\tFixture owner line\t\towner\n", "utf-8"
    )
    ids = [line.id for line in load_script(paths.scripts, "sw", {}).lines]
    assert ids == ["sw-a", "sw-b", "sw-c", "own-1"]


def _verified_texts(lang: str) -> set[str]:
    texts: set[str] = set()
    for raw in (DEFAULT_CONTENT / "lexicon" / f"{lang}.jsonl").read_text("utf-8").splitlines():
        if raw.strip() and is_verified(json.loads(raw)):
            texts.add(unicodedata.normalize("NFC", json.loads(raw)["text"]).strip())
    for unit in sorted((DEFAULT_CONTENT / lang).glob("*.json")):
        for lesson in json.loads(unit.read_text("utf-8"))["lessons"]:
            for item in lesson["items"]:
                if is_verified(item):
                    texts |= {t for t, _ in item_texts(item)}
    return texts


def test_committed_scripts_hold_only_verified_text() -> None:
    """The committed 00-verified-lessons.tsv files: every line is verified, signed text."""
    for lang in ("sw", "kln-nandi"):
        script = load_script(SCRIPTS_DIR, lang, {})
        assert script.problems == []
        generated = [line for line in script.lines if line.file == FILE_NAME]
        assert generated, lang
        verified = _verified_texts(lang)
        for line in generated:
            assert line.text in verified, line
            assert line.id == TextTarget(lang=lang, text=line.text).id
        # The owner templates are header-only: no Kenyan-language text written by a tool.
        template = SCRIPTS_DIR / lang / "10-owner-template.tsv"
        assert template.read_text("utf-8") == "\t".join(HEADER) + "\n"


def test_owner_candidates_script_loads_whole() -> None:
    """The owner's committed `10-owner-candidates.tsv` (2026-11-24): words and sentences from
    Hollis 1909 plus the owner's own sentences. Its `source` column is a comma-separated list
    (the content id, then the origin), like the generated file's. Every row loads: nothing is
    left out as a duplicate or a bad row, and every word line names a word in the lexicon."""
    path = SCRIPTS_DIR / "kln-nandi" / "10-owner-candidates.tsv"
    rows = [r for r in path.read_text("utf-8").splitlines() if r.strip() and not r.startswith("#")]
    assert rows[0] == "\t".join(HEADER)
    script = load_script(SCRIPTS_DIR, "kln-nandi", {})
    assert script.problems == []
    owner = [line for line in script.lines if line.file == path.name]
    assert len(owner) == len(rows) - 1
    lexicon = {
        json.loads(raw)["id"]
        for raw in (DEFAULT_CONTENT / "lexicon" / "kln-nandi.jsonl").read_text("utf-8").splitlines()
        if raw.strip()
    }
    for line in owner:
        assert unicodedata.is_normalized("NFC", line.text), line.id
        content_id, origin = line.source.split(",")
        assert origin in {"hollis1909", "owner"}, line
        assert content_id.startswith("kln-nandi."), line
        if not content_id.startswith("kln-nandi.s."):  # a word: it is in the lexicon
            assert content_id in lexicon, line
    assert {line.source.split(",")[1] for line in owner} == {"hollis1909", "owner"}


def test_the_same_line_in_two_files_is_one_line_and_no_problem(tmp_path: Path) -> None:
    """A word verified through the owner verification file is in both 00-verified-lessons.tsv and
    20-verify-words.tsv with the same id and text: it is shown once, with no script problem."""
    paths = make_paths(tmp_path)
    first = load_script(paths.scripts, "sw", {}).lines[0]
    (paths.scripts / "sw" / "20-verify-words.tsv").write_text(
        f"id\ttext\tgloss_en\tsource\n{first.id}\t{first.text}\t\tsw.x,owner,verified\n", "utf-8"
    )
    script = load_script(paths.scripts, "sw", {})
    assert script.problems == []
    assert [line.id for line in script.lines].count(first.id) == 1


def test_verify_words_script_loads_whole() -> None:
    """`20-verify-words.tsv` (written by `python -m tamka_ml.units verify`): every line loads, its
    id is the text's id (recordings made from 10-owner-candidates.tsv stay tied to it), and every
    line names a lexicon word, its sources and `verified` or `pending`. A verified word is also in
    00-verified-lessons.tsv with the same id and text, where the studio shows it (once)."""
    path = SCRIPTS_DIR / "kln-nandi" / "20-verify-words.tsv"
    script = load_script(SCRIPTS_DIR, "kln-nandi", {})
    assert script.problems == []
    loaded = {line.id: line.text for line in script.lines}
    rows = [
        row.split("\t")
        for row in path.read_text("utf-8").splitlines()
        if row and not row.startswith("#") and row.split("\t")[0] != "id"
    ]
    assert rows
    for line_id, text, _gloss, source in rows:
        assert line_id == TextTarget(lang="kln-nandi", text=text).id
        assert loaded.get(line_id) == text
        word, *sources, status = source.split(",")
        assert word.startswith("kln-nandi.") and sources and status in {"verified", "pending"}
