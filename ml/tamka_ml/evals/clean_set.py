"""The owner-written Nandi clean set (P6; docs/06 §8.2 → Clean set format).

    uv run python -m tamka_ml.evals.clean_set check ../evals/private/kln-nandi-clean.tsv [--draft]
    uv run python -m tamka_ml.evals.clean_set build ../evals/private/kln-nandi-clean.tsv \
        [--out ../evals/private/sets] [--draft]
    uv run python -m tamka_ml.evals.clean_set normalize ../evals/private/kln-nandi-clean.tsv

The owner writes one TSV (a copy of `evals/templates/kln-nandi-clean.tsv`, filled in a
spreadsheet or text editor): one row per Nandi sentence with its Kiswahili and English meaning.
`build` turns it into two eval sets in the harness's line format (evals/README.md;
`evals/schema/clean-line.schema.json`): `sw-kln-nandi/clean.jsonl` (Kiswahili → Nandi) and
`en-kln-nandi/clean.jsonl` (English → Nandi), plus a `MANIFEST.sha256` for them, so the harness
loads them frozen:

    uv run python -m tamka_ml.evals.run --config configs/eval.v1.yaml \
        --sets ../evals/private/sets --splits clean

**Private until its first run** (docs/06 §3: "never published before the run"): the TSV and the
built sets live under `evals/private/`, which git ignores; `build` refuses to write into the
public `evals/sets/`. A run's results carry each set's SHA-256 and the model outputs, never the
sentences.

Every problem is reported (not just the first), with its line and column. A file is rejected for:
a wrong header; a missing topic or Nandi sentence; no Kiswahili and no English; text that isn't
NFC (`normalize` rewrites the file as NFC); characters outside the language's set (Nandi and
Kiswahili: Latin letters, space and `. , ? ! - …` and apostrophes, no digits); a topic outside
the five of docs/06 §8.2; a Nandi sentence under 2 or over 25 words, or any text over 200
characters; a duplicate id, Nandi sentence, Kiswahili or English source; a Nandi sentence that is
already public (the course content in content/, the voice-studio scripts, or another eval set):
a published sentence is not clean. Unless `--draft`, each set must have 150 to 300 lines.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tamka_ml.evals.systems.dictionary import tokens
from tamka_ml.generate.checks import bad_characters

REPO = Path(__file__).resolve().parents[3]
COLUMNS = ("id", "topic", "kln_nandi", "sw", "en", "alt_kln_nandi", "notes")
TOPICS = ("greetings", "family", "market", "directions", "everyday")  # docs/06 §8.2
PAIRS = {"sw": "sw-kln-nandi", "en": "en-kln-nandi"}
MIN_LINES, MAX_LINES = 150, 300  # per set (docs/06 §8.2: 150 to 300 sentences each)
MIN_WORDS, MAX_WORDS = 2, 25  # a Nandi sentence, not a single word
MAX_CHARS = 200
ALT_SEP = "|"
SOURCE, LICENSE, DIALECT = "owner", "CC-BY-SA-4.0", "nandi"
ID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")
PUBLIC_SETS = REPO / "evals" / "sets"


@dataclass(frozen=True)
class Problem:
    line: int | None
    column: str | None
    message: str

    def __str__(self) -> str:
        where = [f"line {self.line}" if self.line else None, self.column]
        prefix = ", ".join(w for w in where if w)
        return f"{prefix}: {self.message}" if prefix else self.message


@dataclass
class Row:
    line: int
    id: str
    topic: str
    kln_nandi: str
    sw: str
    en: str
    alts: list[str] = field(default_factory=list)
    notes: str = ""


class CleanSetError(ValueError):
    def __init__(self, problems: list[Problem]) -> None:
        self.problems = problems
        super().__init__("; ".join(str(p) for p in problems))


def key(text: str) -> str:
    """Two sentences are the same when NFC, casefolded and without punctuation they match."""
    return " ".join(tokens(text))


def parse(text: str) -> tuple[list[Row], list[Problem]]:
    """Rows of the TSV (comments `#` and blank lines skipped). The first other line is the
    header and must be exactly COLUMNS."""
    rows: list[Row] = []
    problems: list[Problem] = []
    header_seen = False
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        cells = raw.split("\t")
        if not header_seen:
            header_seen = True
            if tuple(c.strip() for c in cells) != COLUMNS:
                problems.append(
                    Problem(
                        n,
                        None,
                        f"the header must be the {len(COLUMNS)} tab-separated "
                        f"columns {', '.join(COLUMNS)} (copy it from the template)",
                    )
                )
                return rows, problems
            continue
        if len(cells) > len(COLUMNS):
            problems.append(Problem(n, None, f"{len(cells)} columns, expected {len(COLUMNS)}"))
            continue
        cells += [""] * (len(COLUMNS) - len(cells))
        for name, value in zip(COLUMNS, cells, strict=True):
            if unicodedata.normalize("NFC", value) != value:
                problems.append(
                    Problem(n, name, "not NFC (run `clean_set normalize FILE` to fix it)")
                )
        cell = dict(zip(COLUMNS, (c.strip() for c in cells), strict=True))
        rows.append(
            Row(
                line=n,
                id=cell["id"],
                topic=cell["topic"],
                kln_nandi=cell["kln_nandi"],
                sw=cell["sw"],
                en=cell["en"],
                alts=[a.strip() for a in cell["alt_kln_nandi"].split(ALT_SEP) if a.strip()],
                notes=cell["notes"],
            )
        )
    if not header_seen:
        problems.append(Problem(None, None, "no header line (copy it from the template)"))
    return rows, problems


def published_texts(
    content: Path, studio: Path | None = None, sets: Path | None = None
) -> dict[str, str]:
    """{sentence key: where it is public} for every Nandi text already published: the lexicon and
    unit files in content/ (any trust), the voice-studio scripts, and other eval sets' refs."""
    seen: dict[str, str] = {}

    def add(text: str, where: str) -> None:
        k = key(text)
        if k:
            seen.setdefault(k, where)

    lexicon = content / "lexicon" / "kln-nandi.jsonl"
    if lexicon.is_file():
        for raw in lexicon.read_text(encoding="utf-8").splitlines():
            if raw.strip():
                row = json.loads(raw)
                add(str(row.get("text", "")), f"content/lexicon ({row.get('id')})")

    def strings(value: Any) -> Iterable[str]:
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for v in value.values():
                yield from strings(v)
        elif isinstance(value, list):
            for v in value:
                yield from strings(v)

    for path in sorted((content / "kln-nandi").glob("**/*.json")):
        for s in strings(json.loads(path.read_text(encoding="utf-8"))):
            add(s, f"content/kln-nandi/{path.name}")
    if studio is not None and studio.is_dir():
        for path in sorted(studio.glob("*.tsv")):
            for raw in path.read_text(encoding="utf-8").splitlines():
                cells = raw.split("\t")
                if len(cells) > 1 and not raw.startswith("#") and cells[0] != "id":
                    add(cells[1], f"voice-studio script {path.name}")
    if sets is not None and sets.is_dir():
        for path in sorted(sets.glob("*/*.jsonl")):
            for raw in path.read_text(encoding="utf-8").splitlines():
                if raw.strip():
                    line = json.loads(raw)
                    if str(line.get("tgt_lang", "")).startswith("kln"):
                        for ref in line.get("refs", []):
                            add(str(ref), f"eval set {path.parent.name}/{path.name}")
    return seen


def _length(text: str, column: str, line: int, problems: list[Problem]) -> None:
    if len(text) > MAX_CHARS:
        problems.append(Problem(line, column, f"{len(text)} characters (at most {MAX_CHARS})"))


def validate(rows: list[Row], published: dict[str, str], *, draft: bool = False) -> list[Problem]:
    problems: list[Problem] = []
    ids: dict[str, int] = {}
    seen: dict[str, dict[str, int]] = {"kln_nandi": {}, "sw": {}, "en": {}}
    for row in rows:
        p = problems.append
        if row.id:
            if not set(row.id) <= ID_CHARS or len(row.id) > 32:
                p(Problem(row.line, "id", "use up to 32 lowercase letters, digits and dashes"))
            if row.id in ids:
                p(Problem(row.line, "id", f"duplicate id (also on line {ids[row.id]})"))
            ids.setdefault(row.id, row.line)
        if not row.topic:
            p(Problem(row.line, "topic", "missing"))
        elif row.topic not in TOPICS:
            p(Problem(row.line, "topic", f"{row.topic!r} is not one of {', '.join(TOPICS)}"))
        if not row.kln_nandi:
            p(Problem(row.line, "kln_nandi", "missing: the Nandi sentence is required"))
        if not row.sw and not row.en:
            p(Problem(row.line, "sw", "give the Kiswahili or the English meaning (or both)"))
        for column, text, lang in (("kln_nandi", row.kln_nandi, "kln-nandi"), ("sw", row.sw, "sw")):
            bad = bad_characters(text, lang)
            if text and bad:
                p(Problem(row.line, column, f"characters not allowed: {' '.join(bad)}"))
        if row.en and not row.en.isprintable():
            p(Problem(row.line, "en", "non-printable characters"))
        for alt in row.alts:
            bad = bad_characters(alt, "kln-nandi")
            if bad:
                p(Problem(row.line, "alt_kln_nandi", f"characters not allowed: {' '.join(bad)}"))
            _length(alt, "alt_kln_nandi", row.line, problems)
        for column, text in (("kln_nandi", row.kln_nandi), ("sw", row.sw), ("en", row.en)):
            _length(text, column, row.line, problems)
        if row.kln_nandi:
            words = len(tokens(row.kln_nandi))
            if not MIN_WORDS <= words <= MAX_WORDS:
                p(
                    Problem(
                        row.line,
                        "kln_nandi",
                        f"{words} words (a sentence of {MIN_WORDS} to {MAX_WORDS} words)",
                    )
                )
        for column, text in (("kln_nandi", row.kln_nandi), ("sw", row.sw), ("en", row.en)):
            k = key(text)
            if not k:
                continue
            if k in seen[column]:
                hint = (
                    ""
                    if column == "kln_nandi"
                    else ("; another way to say it goes in alt_kln_nandi of that line")
                )
                p(Problem(row.line, column, f"duplicate of line {seen[column][k]}{hint}"))
            seen[column].setdefault(k, row.line)
        nandi = [("kln_nandi", row.kln_nandi)] + [("alt_kln_nandi", a) for a in row.alts]
        for column, text in nandi:
            where = published.get(key(text))
            if text and where:
                p(Problem(row.line, column, f"already public in {where}: not clean"))
    if not draft:
        for src, pair in PAIRS.items():
            n = sum(bool(getattr(r, src)) for r in rows)
            if not MIN_LINES <= n <= MAX_LINES:
                problems.append(
                    Problem(
                        None,
                        None,
                        f"{pair}: {n} lines; a clean set has {MIN_LINES} to "
                        f"{MAX_LINES} (use --draft to check a file in progress)",
                    )
                )
    return problems


def to_lines(rows: list[Row]) -> dict[str, list[dict[str, Any]]]:
    """The two sets in the harness's line format (evals/README.md)."""
    out: dict[str, list[dict[str, Any]]] = {pair: [] for pair in PAIRS.values()}
    for n, row in enumerate(rows, 1):
        suffix = row.id or f"{n:04d}"
        for src_col, pair in PAIRS.items():
            src = getattr(row, src_col)
            if not src:
                continue
            out[pair].append(
                {
                    "id": f"{pair}.clean.{suffix}",
                    "src_lang": src_col,
                    "tgt_lang": "kln-nandi",
                    "src": src,
                    "refs": [row.kln_nandi, *row.alts],
                    "domain": row.topic,
                    "dialect": DIALECT,
                    "source": SOURCE,
                    "license": LICENSE,
                    "notes": row.notes,
                }
            )
    return out


def write_sets(sets: dict[str, list[dict[str, Any]]], out: Path) -> list[Path]:
    """Write `{pair}/clean.jsonl` and a MANIFEST.sha256 for them (refuses an existing set file:
    a frozen set is never edited; add clean.v2)."""
    public = PUBLIC_SETS.resolve()
    target = out.resolve()
    if target == public or public in target.parents:
        raise CleanSetError(
            [
                Problem(
                    None,
                    None,
                    "the clean set stays private until its first run (docs/06 "
                    "§8.2): write it under evals/private/, never into evals/sets/",
                )
            ]
        )
    written: list[Path] = []
    for pair, lines in sets.items():
        if not lines:
            continue
        path = out / pair / "clean.jsonl"
        if path.exists():
            raise CleanSetError(
                [
                    Problem(
                        None,
                        None,
                        f"{path} exists: frozen sets are never "
                        "edited (move it away or write clean.v2)",
                    )
                ]
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines), encoding="utf-8"
        )
        written.append(path)
    manifest = out / "MANIFEST.sha256"
    rows = sorted(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  ./{p.relative_to(out).as_posix()}"
        for p in out.glob("*/*.jsonl")
    )
    manifest.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return written


def load(
    path: Path, *, content: Path, studio: Path | None, sets: Path | None, draft: bool
) -> list[Row]:
    """Parse and validate an owner file; raises CleanSetError with every problem."""
    rows, problems = parse(path.read_text(encoding="utf-8"))
    if not problems:
        problems = validate(rows, published_texts(content, studio, sets), draft=draft)
    if problems:
        raise CleanSetError(problems)
    return rows


def _not_ignored(path: Path) -> bool:
    """True when git tracks or would track this file (best effort; False outside a repo)."""
    try:
        result = subprocess.run(
            ["git", "check-ignore", "-q", str(path)], cwd=path.parent, capture_output=True
        )
    except OSError:
        return False
    return result.returncode == 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tamka_ml.evals.clean_set", description=__doc__)
    parser.add_argument("command", choices=["check", "build", "normalize"])
    parser.add_argument("file", type=Path, help="the owner's TSV")
    parser.add_argument("--out", type=Path, default=REPO / "evals" / "private" / "sets")
    parser.add_argument("--draft", action="store_true", help="don't enforce 150 to 300 lines")
    parser.add_argument("--content", type=Path, default=REPO / "content")
    parser.add_argument(
        "--studio",
        type=Path,
        default=REPO / "research" / "voices" / "studio" / "scripts" / "kln-nandi",
    )
    parser.add_argument("--sets", type=Path, default=PUBLIC_SETS, help="public eval sets")
    args = parser.parse_args(argv)
    if not args.file.is_file():
        print(
            f"error: {args.file} not found (copy evals/templates/kln-nandi-clean.tsv)",
            file=sys.stderr,
        )
        return 1
    if args.command == "normalize":
        text = args.file.read_text(encoding="utf-8")
        fixed = unicodedata.normalize("NFC", text)
        args.file.write_text(fixed, encoding="utf-8")
        print(f"{args.file}: {'rewritten as NFC' if fixed != text else 'already NFC'}")
        return 0
    if _not_ignored(args.file):
        print(
            f"warning: git would track {args.file}; keep the clean set under evals/private/ "
            "until its first run (docs/06 §8.2)",
            file=sys.stderr,
        )
    try:
        rows = load(
            args.file, content=args.content, studio=args.studio, sets=args.sets, draft=args.draft
        )
    except CleanSetError as exc:
        print(f"{args.file}: {len(exc.problems)} problem(s)", file=sys.stderr)
        for problem in exc.problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    sets = to_lines(rows)
    topics = Counter(r.topic for r in rows)
    print(f"{args.file}: {len(rows)} sentences, OK")
    print("  " + ", ".join(f"{pair} {len(lines)} lines" for pair, lines in sets.items()))
    print("  topics: " + ", ".join(f"{t} {topics.get(t, 0)}" for t in TOPICS))
    if args.command == "build":
        try:
            written = write_sets(sets, args.out)
        except CleanSetError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        for path in written:
            print(f"wrote {path}")
        print(f"wrote {args.out / 'MANIFEST.sha256'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
