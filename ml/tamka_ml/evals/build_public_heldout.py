"""Build the sw→kln public held-out eval set from the USIU-Africa et al. corpus (owner, 2026-11-23).

    uv run python -m tamka_ml.evals.build_public_heldout --zip PATH/TO/v1.0.0.zip \\
        --out ../evals/sets/sw-kln/public-heldout.jsonl

Source: "Parallel Corpora for Kiswahili and Kidaw'ida, Kalenjin and Dholuo" v1.0.0
(USIU-Africa, Kabarak University, Maseno University; funded by the Lacuna Fund),
doi:10.5281/zenodo.13355021. Zenodo record licence: CC BY 4.0; the repository's LICENSE file is
Apache-2.0. Both allow redistribution with attribution (docs/06 → Licence register).

The corpus says "Kalenjin" without a dialect, so the pair is sw-kln with dialect "mixed", not
Nandi. It has been public since 2024-08, so LLMs (and LoRAs trained on it) may have seen it:
every line is flagged, and /quality labels the split "contamination risk".

Deterministic: the zip's SHA-256 is pinned; rows that aren't valid UTF-8 are dropped (not
guessed), text is space-collapsed and NFC, empty and duplicate pairs are dropped, all Kalenjin
translations of the same Kiswahili sentence become references of one line, sources of 3 to 20
words are kept, and `SIZE` sources are sampled with `SEED`.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import random
import sys
import unicodedata
import zipfile
from pathlib import Path
from typing import Any

ZIP_SHA256 = "95708accbd14717624f81135e1a2fc04db42a0a047008660a915d3058d823341"
CSV_NAME = "Kalenjin-Kiswahili-Parallel-Corpus.csv"
SEED = 13
SIZE = 200
MIN_WORDS, MAX_WORDS = 3, 20
SOURCE = (
    "USIU-Africa, Kabarak University and Maseno University (Lacuna Fund): Parallel Corpora for "
    "Kiswahili and Kidaw'ida, Kalenjin and Dholuo v1.0.0, doi:10.5281/zenodo.13355021"
)
LICENSE = "CC-BY-4.0"
NOTES = "public corpus since 2024-08: contamination risk; Kalenjin dialect not recorded"


class BuildError(ValueError):
    pass


def clean(text: str) -> str:
    return unicodedata.normalize("NFC", " ".join(text.split()))


def read_pairs(raw: bytes) -> tuple[list[tuple[str, str]], dict[str, int]]:
    """(kalenjin, kiswahili) pairs and counts of what was dropped."""
    dropped = {"not_utf8": 0, "empty": 0, "duplicate": 0}
    good_lines: list[str] = []
    for line in raw.split(b"\n"):
        try:
            good_lines.append(line.decode("utf-8"))
        except UnicodeDecodeError:
            dropped["not_utf8"] += 1
    rows = list(csv.reader(io.StringIO("\n".join(good_lines))))
    if not rows or [c.strip() for c in rows[0]] != ["Kalenjin", "Kiswahili"]:
        raise BuildError("unexpected header (want Kalenjin,Kiswahili)")
    seen: set[tuple[str, str]] = set()
    pairs: list[tuple[str, str]] = []
    for row in rows[1:]:
        if len(row) != 2:
            dropped["empty"] += 1
            continue
        kln, sw = clean(row[0]), clean(row[1])
        if not kln or not sw:
            dropped["empty"] += 1
            continue
        if (kln, sw) in seen:
            dropped["duplicate"] += 1
            continue
        seen.add((kln, sw))
        pairs.append((kln, sw))
    return pairs, dropped


def build(
    pairs: list[tuple[str, str]], *, size: int = SIZE, seed: int = SEED
) -> list[dict[str, Any]]:
    refs: dict[str, list[str]] = {}
    for kln, sw in pairs:
        if MIN_WORDS <= len(sw.split()) <= MAX_WORDS:
            refs.setdefault(sw, [])
            if kln not in refs[sw]:
                refs[sw].append(kln)
    sources = sorted(refs)
    if len(sources) < size:
        raise BuildError(f"only {len(sources)} usable sources, need {size}")
    picked = sorted(random.Random(seed).sample(sources, size))
    return [
        {
            "id": f"sw-kln.public-heldout.{n:04d}",
            "src_lang": "sw",
            "tgt_lang": "kln",
            "src": src,
            "refs": refs[src],
            "dialect": "mixed",
            "source": SOURCE,
            "license": LICENSE,
            "notes": NOTES,
        }
        for n, src in enumerate(picked, 1)
    ]


def read_zip(path: Path) -> bytes:
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != ZIP_SHA256:
        raise BuildError(f"{path}: SHA-256 {digest} is not the pinned v1.0.0 zip")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [n for n in zf.namelist() if n.endswith("/" + CSV_NAME) or n == CSV_NAME]
        if len(names) != 1:
            raise BuildError(f"{CSV_NAME} not found in the zip")
        return zf.read(names[0])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tamka_ml.evals.build_public_heldout")
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        pairs, dropped = read_pairs(read_zip(args.zip))
        lines = build(pairs)
    except BuildError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.out.exists():
        print(f"error: {args.out} exists; frozen sets are never rewritten", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(json.dumps(line, ensure_ascii=False) for line in lines) + "\n"
    args.out.write_text(text, encoding="utf-8")
    multi = sum(1 for line in lines if len(line["refs"]) > 1)
    print(f"{len(pairs)} unique pairs; dropped {dropped}")
    print(f"wrote {len(lines)} lines ({multi} with several references) to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
