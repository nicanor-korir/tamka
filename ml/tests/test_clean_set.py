"""P6 Nandi clean set: the owner's TSV format, the validator and the builder.

No Nandi is written here: every "sentence" is an obvious placeholder ("zzfake …", ASCII letters
only so the Nandi character check passes). The real set is written by the owner and never
committed before its first run (docs/06 §8.2).
"""

import hashlib
import json
import shutil
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tamka_ml.evals.clean_set import (
    COLUMNS,
    NOTICE,
    PUBLIC_SETS,
    TOPICS,
    CleanSetError,
    load,
    main,
    parse,
    publish,
    published_texts,
    to_lines,
    validate,
    write_sets,
)
from tamka_ml.evals.run import ConfigError, run, write_results
from tamka_ml.evals.sets import MANIFEST, load_sets, published_records, read_manifest

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "evals" / "templates" / "kln-nandi-clean.tsv"
SCHEMA = REPO / "evals" / "schema" / "clean-line.schema.json"
HEADER = "\t".join(COLUMNS)


def tag(i: int) -> str:
    """0 → "a", 25 → "z", 26 → "ba": a letters-only counter (Nandi text allows no digits)."""
    out = ""
    while True:
        out = chr(ord("a") + i % 26) + out
        i //= 26
        if i == 0:
            return out


def row(i: int, **cells: str) -> str:
    values = {
        "id": "",
        "topic": TOPICS[i % len(TOPICS)],
        "kln_nandi": f"zzfake {tag(i)} sentence",
        "sw": f"zzsw {tag(i)} sentensi",
        "en": f"zzen {tag(i)} sentence",
        "alt_kln_nandi": "",
        "notes": "",
    } | cells
    return "\t".join(values[c] for c in COLUMNS)


def tsv(*rows: str, comments: bool = True) -> str:
    head = "# a comment\n\n" if comments else ""
    return head + HEADER + "\n" + "".join(r + "\n" for r in rows)


def full(n: int = 150) -> str:
    return tsv(*(row(i) for i in range(n)))


@pytest.fixture
def content(tmp_path: Path) -> Path:
    """A content tree with one public Nandi word and one public unit string (placeholders)."""
    root = tmp_path / "content"
    (root / "lexicon").mkdir(parents=True)
    (root / "kln-nandi").mkdir()
    (root / "lexicon" / "kln-nandi.jsonl").write_text(
        json.dumps({"id": "kln-nandi.zz", "lang": "kln-nandi", "text": "zzpublic word here"})
        + "\n",
        encoding="utf-8",
    )
    (root / "kln-nandi" / "unit-01.json").write_text(
        json.dumps({"lessons": [{"items": [{"prompt": {"text": "Zzpublic unit line!"}}]}]}),
        encoding="utf-8",
    )
    return root


def problems(text: str, content: Path, *, draft: bool = False) -> list[str]:
    rows, found = parse(text)
    if not found:
        found = validate(rows, published_texts(content), draft=draft)
    return [str(p) for p in found]


def test_a_complete_file_builds_two_frozen_sets(content: Path, tmp_path: Path) -> None:
    path = tmp_path / "clean.tsv"
    path.write_text(full(), encoding="utf-8")
    rows = load(path, content=content, studio=None, sets=None, draft=False)
    sets = to_lines(rows)
    assert {k: len(v) for k, v in sets.items()} == {"sw-kln-nandi": 150, "en-kln-nandi": 150}
    out = tmp_path / "private" / "sets"
    written = write_sets(sets, out)
    assert sorted(p.relative_to(out).as_posix() for p in written) == [
        "en-kln-nandi/clean.jsonl",
        "sw-kln-nandi/clean.jsonl",
    ]
    bundle = load_sets(out)  # the harness loads them frozen, as split "clean"
    assert bundle.frozen and {s.split for s in bundle.sets} == {"clean"}
    first = bundle.sets[0].lines[0]
    assert first.tgt_lang == "kln-nandi" and first.dialect == "nandi" and first.domain
    with pytest.raises(CleanSetError, match="never edited"):
        write_sets(sets, out)


def test_lines_follow_the_schema() -> None:
    schema = json.loads(SCHEMA.read_text("utf-8"))
    rows, _ = parse(tsv(row(0, id="my-id", alt_kln_nandi="zzalt one | zzalt two"), row(1, en="")))
    lines = [x for lines in to_lines(rows).values() for x in lines]
    assert len(lines) == 3  # row 1 has no English: only the Kiswahili line
    for line in lines:
        assert set(line) == set(schema["required"]) == set(schema["properties"])
        assert line["domain"] in schema["properties"]["domain"]["enum"]
        assert line["src_lang"] in schema["properties"]["src_lang"]["enum"]
        for k in ("tgt_lang", "dialect", "source", "license"):
            assert line[k] == schema["properties"][k]["const"]
    assert lines[0]["id"] == "sw-kln-nandi.clean.my-id"
    assert lines[0]["refs"] == ["zzfake a sentence", "zzalt one", "zzalt two"]
    assert {x["id"] for x in lines if x["src_lang"] == "sw"} >= {"sw-kln-nandi.clean.0002"}
    assert schema["properties"]["domain"]["enum"] == list(TOPICS)


@pytest.mark.parametrize(
    ("bad_row", "expected"),
    [
        (row(0, topic=""), "line 4, topic: missing"),
        (row(0, topic="weather"), "is not one of greetings"),
        (row(0, kln_nandi=""), "the Nandi sentence is required"),
        (row(0, sw="", en=""), "give the Kiswahili or the English meaning"),
        (row(0, kln_nandi="zzfake 12 sentence"), "characters not allowed: 1 2"),
        (row(0, kln_nandi="zzfake"), "1 words (a sentence of 2 to 25 words)"),
        (row(0, kln_nandi=" ".join(["zzw"] * 26)), "26 words"),
        (row(0, en="x" * 201), "201 characters (at most 200)"),
        (row(0, id="Bad ID"), "lowercase letters, digits and dashes"),
        (row(0, kln_nandi="zzpublic word here"), "already public in content/lexicon"),
        (row(0, kln_nandi="zzpublic unit line"), "already public in content/kln-nandi/unit-01"),
        (row(0, alt_kln_nandi="zzpublic word here"), "alt_kln_nandi: already public"),
        (row(0, sw="zzsw café"), "line 4, sw: not NFC"),
        (row(0) + "\textra", "8 columns, expected 7"),
    ],
)
def test_bad_rows_are_rejected_with_their_line_and_column(
    content: Path, bad_row: str, expected: str
) -> None:
    found = problems(tsv(bad_row), content, draft=True)
    assert any(expected in p for p in found), found


def test_duplicates_are_rejected(content: Path) -> None:
    found = problems(
        tsv(
            row(0, id="one"),
            row(1, id="one"),
            row(2, kln_nandi="ZZFAKE a sentence."),  # same as row 0 once normalised
            row(3, sw="zzsw a sentensi"),
        ),
        content,
        draft=True,
    )
    assert "line 5, id: duplicate id (also on line 4)" in found
    assert "line 6, kln_nandi: duplicate of line 4" in found
    assert any(p.startswith("line 7, sw: duplicate of line 4; another way") for p in found)


def test_size_bounds_unless_draft(content: Path) -> None:
    found = problems(full(10), content)
    assert any("sw-kln-nandi: 10 lines; a clean set has 150 to 300" in p for p in found)
    assert problems(full(10), content, draft=True) == []
    assert any("301 lines" in p for p in problems(full(301), content))


def test_header_must_match_the_template(content: Path) -> None:
    assert problems("id\ttopic\tnandi\n" + row(0), content, draft=True) == [
        "line 1: the header must be the 7 tab-separated columns id, topic, kln_nandi, sw, en, "
        "alt_kln_nandi, notes (copy it from the template)"
    ]
    assert problems("# only comments\n", content, draft=True) == [
        "no header line (copy it from the template)"
    ]


def test_the_template_is_a_valid_empty_draft(content: Path) -> None:
    text = TEMPLATE.read_text("utf-8")
    assert unicodedata.is_normalized("NFC", text)
    rows, found = parse(text)
    assert rows == [] and found == []
    assert problems(text, content, draft=True) == []


def test_public_texts_include_studio_scripts_and_eval_sets(tmp_path: Path, content: Path) -> None:
    studio = tmp_path / "studio"
    studio.mkdir()
    (studio / "10-owner.tsv").write_text(
        "# comment\nid\ttext\tgloss_en\tsource\nx\tZzstudio line\tsomething\towner\n", "utf-8"
    )
    sets = tmp_path / "sets" / "sw-kln-nandi"
    sets.mkdir(parents=True)
    (sets / "smoke.jsonl").write_text(
        json.dumps({"tgt_lang": "kln-nandi", "refs": ["zzsmoke ref"]}) + "\n", "utf-8"
    )
    public = published_texts(content, studio, tmp_path / "sets")
    assert "zzstudio line" in public and "zzsmoke ref" in public and "id" not in public
    assert published_texts(content)["zzpublic word here"].startswith("content/lexicon")


def test_the_real_repo_content_is_scanned() -> None:
    """The defaults read the real content, studio scripts and public sets (no Nandi written)."""
    public = published_texts(
        REPO / "content",
        REPO / "research" / "voices" / "studio" / "scripts" / "kln-nandi",
        PUBLIC_SETS,
    )
    assert len(public) > 100


def test_build_never_writes_into_the_public_sets(content: Path) -> None:
    rows, _ = parse(full(2))
    with pytest.raises(CleanSetError, match="stays private"):
        write_sets(to_lines(rows), PUBLIC_SETS)
    with pytest.raises(CleanSetError, match="stays private"):
        write_sets(to_lines(rows), PUBLIC_SETS / "sw-kln-nandi")


def test_cli(content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "clean.tsv"
    path.write_text(full(3), encoding="utf-8")
    base = [
        "--content",
        str(content),
        "--studio",
        str(tmp_path / "none"),
        "--sets",
        str(tmp_path / "none"),
    ]
    assert main(["check", str(path), *base]) == 1
    assert "150 to 300" in capsys.readouterr().err
    assert main(["check", str(path), "--draft", *base]) == 0
    assert "3 sentences, OK" in capsys.readouterr().out
    out = tmp_path / "private"
    assert main(["build", str(path), "--draft", "--out", str(out), *base]) == 0
    assert (out / "sw-kln-nandi" / "clean.jsonl").is_file()
    assert (out / "MANIFEST.sha256").read_text("utf-8").count("clean.jsonl") == 2
    # normalize rewrites a decomposed file as NFC
    path.write_text(full(1).replace("zzsw a", "zzsw café a"), encoding="utf-8")
    assert main(["check", str(path), "--draft", *base]) == 1
    assert "not NFC" in capsys.readouterr().err
    assert main(["normalize", str(path)]) == 0
    assert main(["check", str(path), "--draft", *base]) == 1  # é is not a Kiswahili letter
    assert "characters not allowed: é" in capsys.readouterr().err
    assert main(["check", str(tmp_path / "missing.tsv")]) == 1


def test_build_can_write_a_later_rounds_set(content: Path, tmp_path: Path) -> None:
    path = tmp_path / "clean.tsv"
    path.write_text(full(3), encoding="utf-8")
    out = tmp_path / "private" / "sets-v2"
    base = ["--content", str(content), "--studio", str(tmp_path / "no"), "--sets", str(tmp_path)]
    build = ["build", str(path), "--draft", "--out", str(out)]
    assert main([*build, "--set-version", "2", *base]) == 0
    assert {(s.name, s.split) for s in load_sets(out).sets} == {
        ("sw-kln-nandi/clean.v2", "clean"),
        ("en-kln-nandi/clean.v2", "clean"),
    }
    assert main([*build, "--set-version", "0"]) == 1


# Publishing (owner decision 2026-11-24): private until its first run, then in git and public.

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def freeze(root: Path) -> None:
    rows = sorted(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  ./{p.relative_to(root).as_posix()}"
        for p in root.glob("*/*.jsonl")
    )
    (root / MANIFEST).write_text("\n".join(rows) + "\n", encoding="utf-8")


@pytest.fixture
def lifecycle(content: Path, tmp_path: Path) -> dict[str, Path]:
    """A private placeholder clean set (built as the owner would), a copy of the public sets,
    an empty results directory and a harness config whose public sets are that copy."""
    tsv_path = tmp_path / "clean.tsv"
    tsv_path.write_text(full(150), encoding="utf-8")
    rows = load(tsv_path, content=content, studio=None, sets=None, draft=False)
    private = tmp_path / "private" / "sets"
    write_sets(to_lines(rows), private)
    public = tmp_path / "public"
    shutil.copytree(PUBLIC_SETS, public)
    (tmp_path / "lexicon").mkdir()
    for lang in ("sw", "kln-nandi"):
        shutil.copy(REPO / "content" / "lexicon" / f"{lang}.jsonl", tmp_path / "lexicon")
    config = tmp_path / "eval.yaml"
    config.write_text(
        "version: 1\nseed: 13\nsets_dir: public\nresults_dir: results\n"
        "splits: [smoke, public-heldout, clean]\nbootstrap_samples: 20\n"
        "systems:\n  dict-baseline:\n    kind: dict\n    lexicon_dir: lexicon\n",
        encoding="utf-8",
    )
    results = tmp_path / "results"
    results.mkdir()
    return {"private": private, "public": public, "results": results, "config": config}


def first_run(paths: dict[str, Path]) -> dict[str, Any]:
    """The clean set's first run, on the private sets (`--sets`), written to the results."""
    record = run(paths["config"], sets_dir=paths["private"], splits=["clean"], now=NOW)
    write_results(record, paths["results"])
    return record


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_publish_refuses_a_set_no_run_has_scored(lifecycle: dict[str, Path]) -> None:
    before = snapshot(lifecycle["public"])
    with pytest.raises(CleanSetError) as err:
        publish(lifecycle["private"], public=lifecycle["public"], results=lifecycle["results"])
    found = [str(p) for p in err.value.problems]
    assert len(found) == 2 and all("stays private until its first run" in p for p in found)
    assert snapshot(lifecycle["public"]) == before  # nothing written


def test_an_unfrozen_or_different_run_does_not_count(lifecycle: dict[str, Path]) -> None:
    record = first_run(lifecycle)
    path = lifecycle["results"] / f"{record['run_id']}.json"
    data = json.loads(path.read_text("utf-8"))
    path.write_text(json.dumps(data | {"sets_frozen": False}), encoding="utf-8")
    with pytest.raises(CleanSetError, match="stays private until its first run"):
        publish(lifecycle["private"], public=lifecycle["public"], results=lifecycle["results"])
    other = [s | {"sha256": "0" * 64} for s in data["sets"]]
    path.write_text(json.dumps(data | {"sets": other}), encoding="utf-8")
    with pytest.raises(CleanSetError, match="stays private until its first run"):
        publish(lifecycle["private"], public=lifecycle["public"], results=lifecycle["results"])


def test_publish_after_the_first_run(lifecycle: dict[str, Path]) -> None:
    record = first_run(lifecycle)
    run_sets = {s["name"]: s["sha256"] for s in record["sets"]}
    assert set(run_sets) == {"sw-kln-nandi/clean", "en-kln-nandi/clean"}
    public, results = lifecycle["public"], lifecycle["results"]
    old_manifest = read_manifest(public)

    written, skipped = publish(lifecycle["private"], public=public, results=results, now=NOW)
    assert skipped == []
    assert sorted(p.relative_to(public).as_posix() for p in written) == [
        MANIFEST,
        "en-kln-nandi/NOTICE.md",
        "en-kln-nandi/clean.jsonl",
        "en-kln-nandi/clean.published.json",
        "sw-kln-nandi/NOTICE.md",
        "sw-kln-nandi/clean.jsonl",
        "sw-kln-nandi/clean.published.json",
    ]
    # Byte for byte the files the run scored: same names and SHA-256, frozen in the manifest.
    bundle = load_sets(public)
    assert bundle.frozen
    assert {s.name: s.sha256 for s in bundle.sets if s.split == "clean"} == run_sets
    for pair in ("sw-kln-nandi", "en-kln-nandi"):
        rel = f"{pair}/clean.jsonl"
        assert (public / rel).read_bytes() == (lifecycle["private"] / rel).read_bytes()
        assert unicodedata.is_normalized("NFC", (public / rel).read_text("utf-8"))
    manifest = read_manifest(public)
    assert {k: v for k, v in manifest.items() if k in old_manifest} == old_manifest
    lines = (public / MANIFEST).read_text("utf-8").splitlines()
    assert lines == sorted(lines, key=lambda line: line.split(maxsplit=1)[1])
    rec = json.loads((public / "sw-kln-nandi" / "clean.published.json").read_text("utf-8"))
    assert rec["published_after_run"] == record["run_id"] and rec["runs"] == [record["run_id"]]
    assert rec["sha256"] == run_sets["sw-kln-nandi/clean"] and rec["lines"] == 150
    assert (rec["source"], rec["license"]) == ("owner", "CC-BY-SA-4.0")
    assert rec["published_at"] == "2026-12-01T09:00:00+00:00"
    notice = (public / "sw-kln-nandi" / NOTICE).read_text("utf-8")
    assert record["run_id"] in notice and "seen data" in notice
    assert set(published_records(public)) == set(run_sets.values())

    # Seen data from now on: the harness refuses to score it as clean again, from the public
    # sets or from the private copy (by hash). Other splits still run.
    for sets_dir in (public, lifecycle["private"]):
        with pytest.raises(ConfigError, match=r"published after run .* not a clean set"):
            run(lifecycle["config"], sets_dir=sets_dir, splits=["clean"], now=NOW)
    assert run(lifecycle["config"], splits=["smoke"], now=NOW)["sets_frozen"] is True

    # Its Nandi lines are public now: a later round's owner file may not reuse them.
    assert "eval set" in published_texts(lifecycle["private"], None, public)["zzfake a sentence"]

    # Publishing again changes nothing.
    before = snapshot(public)
    assert publish(lifecycle["private"], public=public, results=results) == (
        [],
        ["en-kln-nandi/clean", "sw-kln-nandi/clean"],
    )
    assert snapshot(public) == before


def test_publish_never_replaces_a_different_public_set(lifecycle: dict[str, Path]) -> None:
    first_run(lifecycle)
    public, private = lifecycle["public"], lifecycle["private"]
    (public / "en-kln-nandi").mkdir()
    lines = (private / "en-kln-nandi" / "clean.jsonl").read_text("utf-8").splitlines()
    (public / "en-kln-nandi" / "clean.jsonl").write_text(lines[0] + "\n", encoding="utf-8")
    freeze(public)
    before = snapshot(public)
    with pytest.raises(CleanSetError, match="exists with other content"):
        publish(private, public=public, results=lifecycle["results"])
    assert snapshot(public) == before


def test_publish_refuses_text_that_is_not_nfc(lifecycle: dict[str, Path]) -> None:
    private = lifecycle["private"]
    path = private / "sw-kln-nandi" / "clean.jsonl"
    lines = path.read_text("utf-8").splitlines()
    first = json.loads(lines[0]) | {"notes": unicodedata.normalize("NFD", "café")}
    lines[0] = json.dumps(first, ensure_ascii=False)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    freeze(private)
    first_run(lifecycle)
    with pytest.raises(CleanSetError, match="sw-kln-nandi/clean: not NFC"):
        publish(private, public=lifecycle["public"], results=lifecycle["results"])


def test_cli_publish(lifecycle: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    args = ["publish", str(lifecycle["private"]), "--sets", str(lifecycle["public"])]
    args += ["--results", str(lifecycle["results"])]
    assert main(args) == 1
    assert "stays private until its first run" in capsys.readouterr().err
    first_run(lifecycle)
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "clean.published.json" in out and "fresh owner-written set" in out
    assert main(args) == 0
    assert "sw-kln-nandi/clean: already published" in capsys.readouterr().out
    assert main(["publish", str(lifecycle["results"] / "missing")]) == 1
