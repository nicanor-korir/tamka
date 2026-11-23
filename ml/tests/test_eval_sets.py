"""M6-01: eval set format and the frozen-manifest check."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from tamka_ml.evals.sets import MANIFEST, SetError, load_sets, main, sha256_file

REPO_SETS = Path(__file__).resolve().parents[2] / "evals" / "sets"


def line(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "en-sw.smoke.0001",
        "src_lang": "en",
        "tgt_lang": "sw",
        "src": "Goodbye",
        "refs": ["Kwaheri"],
        "source": "tamka-seed",
        "license": "CC-BY-SA-4.0",
    }
    return base | overrides


def write_set(root: Path, rel: str, lines: list[dict[str, Any]]) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n"
    path.write_text(text, encoding="utf-8")
    return path


def freeze(root: Path) -> None:
    rows = [f"{sha256_file(p)}  ./{p.relative_to(root)}" for p in sorted(root.glob("*/*.jsonl"))]
    (root / MANIFEST).write_text("\n".join(rows) + "\n", encoding="utf-8")


@pytest.fixture
def sets(tmp_path: Path) -> Path:
    write_set(tmp_path, "en-sw/smoke.jsonl", [line(), line(id="en-sw.smoke.0002", src="Hi")])
    freeze(tmp_path)
    return tmp_path


def test_the_committed_sets_match_their_manifest() -> None:
    bundle = load_sets(REPO_SETS)
    assert bundle.frozen and bundle.problems == []
    assert {(s.name, s.split) for s in bundle.sets} == {
        ("en-ki/smoke", "smoke"),
        ("en-sw/smoke", "smoke"),
        ("sw-kln-nandi/smoke", "smoke"),
        ("sw-kln/public-heldout", "public-heldout"),
    }
    heldout = next(s for s in bundle.sets if s.split == "public-heldout")
    assert len(heldout.lines) == 200
    assert {(line.tgt_lang, line.dialect) for line in heldout.lines} == {("kln", "mixed")}
    assert bundle.manifest_sha == sha256_file(REPO_SETS / MANIFEST)


def test_loads_a_frozen_set(sets: Path) -> None:
    bundle = load_sets(sets)
    (s,) = bundle.sets
    assert (s.lang_pair, s.split, len(s.lines)) == ("en-sw", "smoke", 2)
    assert s.lines[0].refs == ("Kwaheri",)


def test_an_edited_set_is_refused(sets: Path) -> None:
    write_set(sets, "en-sw/smoke.jsonl", [line(refs=["Kwa heri"])])
    with pytest.raises(SetError, match="hash does not match"):
        load_sets(sets)


def test_an_unlisted_set_is_refused(sets: Path) -> None:
    write_set(sets, "en-sw/clean.jsonl", [line(id="en-sw.clean.0001")])
    with pytest.raises(SetError, match="not in MANIFEST"):
        load_sets(sets)


def test_a_listed_but_missing_set_is_refused(sets: Path) -> None:
    (sets / "en-sw/smoke.jsonl").unlink()
    with pytest.raises(SetError, match=r"listed in MANIFEST\.sha256 but missing"):
        load_sets(sets)


def test_allow_unfrozen_records_the_problem(sets: Path) -> None:
    write_set(sets, "en-sw/clean.v2.jsonl", [line(id="en-sw.clean.0001")])
    bundle = load_sets(sets, allow_unfrozen=True)
    assert not bundle.frozen
    assert bundle.problems == ["en-sw/clean.v2.jsonl: not in MANIFEST.sha256"]
    assert {(s.version, s.split) for s in bundle.sets} == {
        ("clean.v2", "clean"),
        ("smoke", "smoke"),
    }


def test_missing_manifest(tmp_path: Path) -> None:
    write_set(tmp_path, "en-sw/smoke.jsonl", [line()])
    with pytest.raises(SetError, match="missing"):
        load_sets(tmp_path)


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        (line(refs=[]), "missing refs"),
        (line(license="CC-BY-NC-4.0"), "not in the licence register"),
        (line(src="Ni\u0303 wega"), "not NFC"),  # decomposed ĩ
        (line(src_lang="sw", tgt_lang="en"), "sw-en line in the en-sw directory"),
        (line(tgt_lang="xx"), "unknown language"),
    ],
)
def test_invalid_lines(tmp_path: Path, bad: dict[str, Any], message: str) -> None:
    write_set(tmp_path, "en-sw/smoke.jsonl", [bad])
    freeze(tmp_path)
    with pytest.raises(SetError, match=message):
        load_sets(tmp_path)


def test_kalenjin_targets_need_a_dialect(tmp_path: Path) -> None:
    write_set(
        tmp_path,
        "sw-kln-nandi/smoke.jsonl",
        [line(id="x", src_lang="sw", tgt_lang="kln-nandi", src="Habari", refs=["Chamgei"])],
    )
    freeze(tmp_path)
    with pytest.raises(SetError, match="dialect is required"):
        load_sets(tmp_path)


def test_duplicate_ids_and_unknown_splits(tmp_path: Path) -> None:
    write_set(tmp_path, "en-sw/smoke.jsonl", [line(), line()])
    freeze(tmp_path)
    with pytest.raises(SetError, match="duplicate id"):
        load_sets(tmp_path)
    shutil.rmtree(tmp_path / "en-sw")
    write_set(tmp_path, "en-sw/dev.jsonl", [line()])
    freeze(tmp_path)
    with pytest.raises(SetError, match="unknown split"):
        load_sets(tmp_path)


def test_cli(sets: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(sets)]) == 0
    assert "1 sets, frozen" in capsys.readouterr().out
    write_set(sets, "en-sw/smoke.jsonl", [line(refs=["changed"])])
    assert main([str(sets)]) == 1
    assert "hash does not match" in capsys.readouterr().err
    assert main([str(sets), "--allow-unfrozen"]) == 0
    assert "UNFROZEN" in capsys.readouterr().out
