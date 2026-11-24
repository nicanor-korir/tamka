"""P6 Nandi clean set: the owner's TSV format, the validator and the builder.

No Nandi is written here: every "sentence" is an obvious placeholder ("zzfake …", ASCII letters
only so the Nandi character check passes). The real set is written by the owner and never
committed before its first run (docs/06 §8.2).
"""

import json
import unicodedata
from pathlib import Path

import pytest

from tamka_ml.evals.clean_set import (
    COLUMNS,
    PUBLIC_SETS,
    TOPICS,
    CleanSetError,
    load,
    main,
    parse,
    published_texts,
    to_lines,
    validate,
    write_sets,
)
from tamka_ml.evals.sets import load_sets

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
