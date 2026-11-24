"""Frozen eval sets (M6-01; format in evals/README.md, rules in docs/06 → Eval harness v1).

    uv run python -m tamka_ml.evals.sets ../evals/sets [--allow-unfrozen]

`evals/sets/{lang_pair}/{split}.jsonl`, one JSON object per line. `MANIFEST.sha256` lists the
SHA-256 of every set file (`sha256sum` format). A run refuses sets whose hash doesn't match, and
set files the manifest doesn't list, unless `--allow-unfrozen` (drafts only; such runs are marked
unfrozen and never published). A set is never edited after freezing: add `clean.v2.jsonl`.

A clean set published after its first run (`clean_set publish`, docs/06 §8.2) has a record next
to it, `{lang_pair}/{stem}.published.json`, with its SHA-256 and `published_after_run`. From then
on it is seen data: the harness refuses to score it as `clean` again (`published_records`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MANIFEST = "MANIFEST.sha256"
PUBLISHED_SUFFIX = ".published.json"  # {lang_pair}/{stem}.published.json: a published clean set
# "kln" = Kalenjin with the dialect not recorded (public corpora); "kln-nandi" = Nandi.
LANGS = frozenset({"en", "sw", "ki", "kln", "kln-nandi"})
# Licences of sources in the licence register (docs/06 §2) that eval lines may carry.
LICENSES = frozenset({"CC-BY-SA-4.0", "CC-BY-4.0"})
# smoke: harness check only. public-heldout: public corpus slice (contamination risk). clean: ours.
SPLITS = ("smoke", "public-heldout", "clean")
REQUIRED = ("id", "src_lang", "tgt_lang", "src", "refs", "source", "license")


class SetError(ValueError):
    """A set file or the manifest is invalid; the message says which line or file."""


@dataclass(frozen=True)
class EvalLine:
    id: str
    src_lang: str
    tgt_lang: str
    src: str
    refs: tuple[str, ...]
    source: str
    license: str
    domain: str | None = None
    dialect: str | None = None
    notes: str = ""


@dataclass(frozen=True)
class EvalSet:
    lang_pair: str
    split: str  # "smoke", "public-heldout" or "clean"
    version: str  # file stem, e.g. "clean.v2"
    path: Path
    sha256: str
    lines: tuple[EvalLine, ...]

    @property
    def name(self) -> str:
        return f"{self.lang_pair}/{self.version}"


@dataclass
class SetsBundle:
    """Every set under a sets directory, plus what the run records about them."""

    root: Path
    manifest_sha: str  # SHA-256 of MANIFEST.sha256 itself
    frozen: bool  # False when --allow-unfrozen let a mismatch or an unlisted file through
    sets: list[EvalSet] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # tolerated only when not frozen


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_manifest(root: Path) -> dict[str, str]:
    """{relative path without "./": sha256}."""
    path = root / MANIFEST
    if not path.is_file():
        raise SetError(f"{path}: missing (freeze the sets first; see evals/README.md)")
    entries: dict[str, str] = {}
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        parts = raw.split(maxsplit=1)
        if len(parts) != 2 or len(parts[0]) != 64:
            raise SetError(f"{MANIFEST}:{n}: expected '<sha256>  <path>'")
        digest, rel = parts[0], parts[1].strip().lstrip("*")
        entries[rel.removeprefix("./")] = digest
    return entries


def _nfc(value: str, where: str) -> str:
    if unicodedata.normalize("NFC", value) != value:
        raise SetError(f"{where}: not NFC (CLAUDE.md rule 3)")
    return value


def parse_line(raw: dict[str, Any], where: str, lang_pair: str) -> EvalLine:
    missing = [k for k in REQUIRED if raw.get(k) in (None, "", [])]
    if missing:
        raise SetError(f"{where}: missing {', '.join(missing)}")
    src_lang, tgt_lang = raw["src_lang"], raw["tgt_lang"]
    if src_lang not in LANGS or tgt_lang not in LANGS:
        raise SetError(f"{where}: unknown language {src_lang!r} or {tgt_lang!r}")
    if f"{src_lang}-{tgt_lang}" != lang_pair:
        raise SetError(f"{where}: {src_lang}-{tgt_lang} line in the {lang_pair} directory")
    if tgt_lang.startswith("kln") and not raw.get("dialect"):
        raise SetError(f"{where}: dialect is required for {tgt_lang}")
    if raw["license"] not in LICENSES:
        raise SetError(f"{where}: licence {raw['license']!r} is not in the licence register")
    refs = raw["refs"]
    if not isinstance(refs, list) or not all(isinstance(r, str) and r for r in refs):
        raise SetError(f"{where}: refs must be a non-empty list of strings")
    return EvalLine(
        id=raw["id"],
        src_lang=src_lang,
        tgt_lang=tgt_lang,
        src=_nfc(raw["src"], f"{where} src"),
        refs=tuple(_nfc(r, f"{where} refs") for r in refs),
        source=raw["source"],
        license=raw["license"],
        domain=raw.get("domain"),
        dialect=raw.get("dialect"),
        notes=raw.get("notes") or "",
    )


def split_of(stem: str) -> str:
    """The split of a file stem ("clean.v2" → "clean"). It decides how /quality labels results."""
    split = stem.split(".", 1)[0]
    if split not in SPLITS:
        raise SetError(f"{stem}.jsonl: unknown split (expected one of {', '.join(SPLITS)})")
    return split


def load_set(root: Path, rel: str) -> EvalSet:
    path = root / rel
    lang_pair = Path(rel).parent.name
    stem = Path(rel).stem
    lines: list[EvalLine] = []
    seen: set[str] = set()
    for n, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw_line.strip():
            continue
        where = f"{rel}:{n}"
        try:
            raw = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            raise SetError(f"{where}: invalid JSON ({exc.msg})") from exc
        line = parse_line(raw, where, lang_pair)
        if line.id in seen:
            raise SetError(f"{where}: duplicate id {line.id}")
        seen.add(line.id)
        lines.append(line)
    if not lines:
        raise SetError(f"{rel}: empty set")
    return EvalSet(lang_pair, split_of(stem), stem, path, sha256_file(path), tuple(lines))


def load_sets(root: Path, *, allow_unfrozen: bool = False) -> SetsBundle:
    """Verify the manifest and load every set. Raises SetError on any mismatch unless
    `allow_unfrozen`, in which case the problems are recorded and `frozen` is False."""
    manifest = read_manifest(root)
    on_disk = sorted(str(p.relative_to(root)) for p in root.glob("*/*.jsonl"))
    problems: list[str] = []
    for rel in on_disk:
        digest = manifest.get(rel)
        if digest is None:
            problems.append(f"{rel}: not in {MANIFEST}")
        elif digest != sha256_file(root / rel):
            problems.append(f"{rel}: hash does not match {MANIFEST} (frozen sets are never edited)")
    problems += [
        f"{rel}: listed in {MANIFEST} but missing" for rel in manifest if rel not in on_disk
    ]
    if problems and not allow_unfrozen:
        raise SetError("; ".join(problems))
    bundle = SetsBundle(
        root=root,
        manifest_sha=sha256_file(root / MANIFEST),
        frozen=not problems,
        problems=problems,
    )
    bundle.sets = [load_set(root, rel) for rel in on_disk]
    return bundle


def published_records(root: Path) -> dict[str, dict[str, Any]]:
    """{sha256: record} of every clean set published under `root` (`*/*.published.json`)."""
    records: dict[str, dict[str, Any]] = {}
    if not root.is_dir():
        return records
    for path in sorted(root.glob(f"*/*{PUBLISHED_SUFFIX}")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SetError(f"{path}: invalid JSON ({exc.msg})") from exc
        digest = record.get("sha256") if isinstance(record, dict) else None
        if not isinstance(digest, str) or len(digest) != 64:
            raise SetError(f"{path}: a published record needs the set's sha256")
        records[digest] = record
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tamka_ml.evals.sets", description=__doc__)
    parser.add_argument("sets_dir", type=Path)
    parser.add_argument("--allow-unfrozen", action="store_true", help="report, don't fail")
    args = parser.parse_args(argv)
    try:
        bundle = load_sets(args.sets_dir, allow_unfrozen=args.allow_unfrozen)
    except SetError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for problem in bundle.problems:
        print(f"warning: {problem}", file=sys.stderr)
    for s in bundle.sets:
        print(f"{s.name}: {len(s.lines)} lines ({s.split}) {s.sha256[:12]}")
    state = "frozen" if bundle.frozen else "UNFROZEN"
    print(f"manifest {bundle.manifest_sha[:12]}: {len(bundle.sets)} sets, {state}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
