"""The sw→kln public held-out builder: deterministic, drops what it can't trust, pins its input.

Rows here are placeholder tokens (not Kalenjin or Kiswahili): the builder is tested on shape only.
"""

import zipfile
from pathlib import Path

import pytest

from tamka_ml.evals.build_public_heldout import BuildError, build, main, read_pairs

HEADER = b"Kalenjin,Kiswahili\n"


def rows(n: int) -> bytes:
    return HEADER + b"".join(f"k{i} a,s{i} one two three\n".encode() for i in range(n))


def test_drops_bad_bytes_empty_and_duplicates() -> None:
    raw = HEADER + b"k1 a,s1 one two three\nk1 a,s1 one two three\n\xa0bad,s2 one two\n,s3 x y z\n"
    pairs, dropped = read_pairs(raw)
    assert pairs == [("k1 a", "s1 one two three")]
    assert dropped == {"not_utf8": 1, "empty": 1, "duplicate": 1}


def test_groups_references_and_samples_deterministically() -> None:
    pairs, _ = read_pairs(rows(30) + b"k0 b,s0 one two three\nk9 short,s9 two\n")
    a = build(pairs, size=10, seed=13)
    assert a == build(pairs, size=10, seed=13)
    assert len(a) == 10 and a[0]["id"] == "sw-kln.public-heldout.0001"
    assert {(x["src_lang"], x["tgt_lang"], x["dialect"]) for x in a} == {("sw", "kln", "mixed")}
    by_src = {x["src"]: x for x in build(pairs, size=30, seed=13)}
    assert by_src["s0 one two three"]["refs"] == ["k0 a", "k0 b"]
    assert "s9 two" not in by_src  # under 3 words
    with pytest.raises(BuildError, match="usable sources"):
        build(pairs, size=31)


def test_refuses_a_zip_that_isnt_the_pinned_release(tmp_path: Path) -> None:
    fake = tmp_path / "v1.0.0.zip"
    with zipfile.ZipFile(fake, "w") as zf:
        zf.writestr("x/Kalenjin-Kiswahili-Parallel-Corpus.csv", rows(300))
    assert main(["--zip", str(fake), "--out", str(tmp_path / "out.jsonl")]) == 1
    assert not (tmp_path / "out.jsonl").exists()
