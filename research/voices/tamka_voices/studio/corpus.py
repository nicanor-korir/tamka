"""`studio build-corpus-script`: Nandi lines from the USIU Kalenjin-Kiswahili corpus (R-13).

    uv run --extra corpus python -m tamka_voices.studio build-corpus-script --lang kln-nandi

Owner, 2026-11-25 (decisions 5, 7 and 8): record 60 minutes each (20 first) from the owner and his
wife; the existing scripts hold about 9 minutes, so add corpus sentences. Training on the USIU
corpus is approved (CC BY 4.0, with attribution, deduplicated against every eval set), and
GlotLID (Apache-2.0) is approved for dialect ranking.

What it does:

1. **Fetch** the pinned v1.0.0 zip from Zenodo (`ZIP_URL`, `ZIP_SHA256`: the same file and pin as
   `ml/tamka_ml/evals/build_public_heldout.py`, which builds the public held-out eval set from it;
   a test keeps the two pins equal). It is cached in the git-ignored `research/voices/out/corpus/`.
   A download that doesn't finish within `DOWNLOAD_BUDGET_S`, or a hash that differs, stops the
   build (`CorpusError`): nothing is written.
2. **Pairs**: the Kalenjin-Kiswahili CSV, read like the held-out builder (rows that aren't UTF-8
   are dropped, never guessed; text space-collapsed and NFC).
3. **Keep** Kalenjin sentences of `MIN_WORDS`-`MAX_WORDS` words, no digits (numbers would need
   spelling-out rules a reviewer signs off) and without `|`; deduplicate exactly and on the
   normalised form (`scripts.match_key`: NFC, case-folded, no punctuation); the Kiswahili sides of
   a repeated sentence are joined (at most two, " / ").
4. **Exclude** every text in any eval set (`evals/sets/**/*.jsonl` and the private
   `evals/private/**/*.jsonl`: `src` and `refs`, either side of a pair), every text in content/
   (lexicon and course files) and every line of the other studio scripts.
5. **Rank** by GlotLID v4 (pinned in `models.lock` → `text_tools`): P(`niq_Latn`, Nandi), highest
   first. "Likely Nandi" = Nandi is GlotLID's top label (Kipsigis `sgc_Latn` is the usual
   runner-up). If the model can't be fetched or loaded (no `corpus` extra), the lines are written
   unranked, in corpus order, and the header says so.
6. **Write** the first `CAP` lines to `scripts/<lang>/30-corpus-candidates.tsv` (`CORPUS_HEADER`:
   id, Kalenjin text, Kiswahili meaning, source, GlotLID score). Line ids are
   `<lang>-usiu-<sha256(text)[:10]>`, so a recording stays tied to its text.

No Kenyan-language text is written here except the corpus's own, as published.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
import time
import urllib.request
import zipfile
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from tamka_voices import DEFAULT_CONTENT, DEFAULT_LOCK, DEFAULT_OUT
from tamka_voices.lock import LockError, TextToolPin, load_lock
from tamka_voices.studio import StudioPaths
from tamka_voices.studio.scripts import (
    CORPUS_HEADER,
    FORBIDDEN_IN_TEXT,
    clean_text,
    load_script,
    match_key,
)

# The pinned corpus: build_public_heldout.py's ZIP_SHA256 and CSV_NAME (test_studio_corpus checks).
ZIP_URL = (
    "https://zenodo.org/records/13355021/files/waleghwa/low-resource-language-data-v1.0.0.zip"
    "?download=1"
)
ZIP_SHA256 = "95708accbd14717624f81135e1a2fc04db42a0a047008660a915d3058d823341"
CSV_NAME = "Kalenjin-Kiswahili-Parallel-Corpus.csv"
SOURCE_ID = "usiu-kalenjin-kiswahili-v1.0.0"
SOURCE_COLUMN = f"{SOURCE_ID} (CC BY 4.0)"
ATTRIBUTION = (
    "USIU-Africa, Kabarak University and Maseno University (Lacuna Fund): Parallel Corpora for "
    "Kiswahili and Kidaw'ida, Kalenjin and Dholuo v1.0.0, doi:10.5281/zenodo.13355021, CC BY 4.0"
)

FILE_NAME = "30-corpus-candidates.tsv"
CAP = 3000  # ~3000 lines x ~3 s ≈ 2.5 h of reading: more than two speakers' 60 minutes each
MIN_WORDS, MAX_WORDS = 4, 15
DOWNLOAD_BUDGET_S = 300.0  # owner: "if it cannot be downloaded within a few minutes, stop"
CACHE_DIR = DEFAULT_OUT / "corpus"
GLOTLID = "glotlid"
NANDI_LABEL = "__label__niq_Latn"
KIPSIGIS_LABEL = "__label__sgc_Latn"
TOP_K = 10


class CorpusError(RuntimeError):
    """The build can't go on (download, hash or format); nothing was written."""


# ───────────── fetching ─────────────

Opener = Callable[[str, float], Any]  # (url, timeout) → a file-like response


def _open(url: str, timeout: float) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": "tamka-research/1"})
    return urllib.request.urlopen(request, timeout=timeout)


def download(
    url: str,
    sha256: str,
    dest: Path,
    *,
    budget_s: float = DOWNLOAD_BUDGET_S,
    opener: Opener = _open,
    clock: Callable[[], float] = time.monotonic,
) -> Path:
    """`dest` if it already has the pinned hash; else download it within `budget_s` seconds and
    check the hash. Raises CorpusError on a timeout, a network error or a different hash."""
    if dest.is_file() and _sha256(dest) == sha256:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    start = clock()
    digest = hashlib.sha256()
    try:
        with opener(url, min(60.0, budget_s)) as response, part.open("wb") as out:
            while True:
                if clock() - start > budget_s:
                    raise CorpusError(
                        f"{url}: not downloaded within {budget_s:.0f} s; stopped (nothing written)"
                    )
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                digest.update(chunk)
                out.write(chunk)
    except OSError as exc:
        part.unlink(missing_ok=True)
        raise CorpusError(f"{url}: download failed ({exc}); stopped (nothing written)") from exc
    except CorpusError:
        part.unlink(missing_ok=True)
        raise
    if digest.hexdigest() != sha256:
        part.unlink(missing_ok=True)
        raise CorpusError(
            f"{url}: SHA-256 {digest.hexdigest()} is not the pinned {sha256}; stopped "
            "(nothing written)"
        )
    part.replace(dest)
    return dest


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ───────────── the corpus ─────────────


def read_zip(data: bytes, sha256: str = ZIP_SHA256) -> bytes:
    if hashlib.sha256(data).hexdigest() != sha256:
        raise CorpusError("the zip is not the pinned v1.0.0 zip (SHA-256 differs)")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [n for n in zf.namelist() if n.endswith("/" + CSV_NAME) or n == CSV_NAME]
        if len(names) != 1:
            raise CorpusError(f"{CSV_NAME} not found in the zip")
        return zf.read(names[0])


def read_pairs(raw: bytes) -> tuple[list[tuple[str, str]], int]:
    """(kalenjin, kiswahili) pairs in corpus order, and how many rows weren't UTF-8. As
    `build_public_heldout.read_pairs`: undecodable rows are dropped, never re-encoded."""
    good: list[str] = []
    not_utf8 = 0
    for line in raw.split(b"\n"):
        try:
            good.append(line.decode("utf-8"))
        except UnicodeDecodeError:
            not_utf8 += 1
    rows = list(csv.reader(io.StringIO("\n".join(good))))
    if not rows or [c.strip() for c in rows[0]] != ["Kalenjin", "Kiswahili"]:
        raise CorpusError("unexpected header (want Kalenjin,Kiswahili)")
    pairs: list[tuple[str, str]] = []
    for row in rows[1:]:
        if len(row) != 2:
            continue
        kln, sw = clean_text(row[0]), clean_text(row[1])
        if kln and sw:
            pairs.append((kln, sw))
    return pairs, not_utf8


# ───────────── exclusions ─────────────


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def eval_texts(roots: Iterable[Path]) -> set[str]:
    """match_key of every `src` and `refs` text in every JSONL eval set under `roots`."""
    keys: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.jsonl")):
            for raw in path.read_text("utf-8").splitlines():
                if not raw.strip():
                    continue
                try:
                    row = json.loads(raw)
                except json.JSONDecodeError:
                    keys.add(match_key(raw))
                    continue
                if not isinstance(row, dict):
                    continue
                texts = [row.get("src"), *list(row.get("refs") or [])]
                keys.update(match_key(t) for t in texts if isinstance(t, str))
    keys.discard("")
    return keys


def content_texts(content_dir: Path) -> set[str]:
    """match_key of every string in content/ (lexicon lines and course files)."""
    keys: set[str] = set()
    if not content_dir.is_dir():
        return keys
    for path in sorted(content_dir.rglob("*.jsonl")):
        for raw in path.read_text("utf-8").splitlines():
            if raw.strip():
                keys.update(match_key(s) for s in _strings(json.loads(raw)))
    for path in sorted(content_dir.rglob("*.json")):
        if "schema" in path.parts:
            continue
        keys.update(match_key(s) for s in _strings(json.loads(path.read_text("utf-8"))))
    keys.discard("")
    return keys


def script_texts(paths: StudioPaths, skip_file: str) -> set[str]:
    """match_key of every line of every studio script, except `skip_file` (the one rebuilt)."""
    keys: set[str] = set()
    if not paths.scripts.is_dir():
        return keys
    for lang_dir in sorted(p for p in paths.scripts.iterdir() if p.is_dir()):
        for line in load_script(paths.scripts, lang_dir.name, {}).lines:
            if line.file != skip_file:
                keys.add(match_key(line.text))
    return keys


# ───────────── ranking ─────────────


class LangId(Protocol):
    def top(self, text: str, k: int) -> list[tuple[str, float]]:
        """The k most likely labels with their probabilities, most likely first."""
        ...


class FastTextLid:
    """GlotLID through the `fasttext` module (the `corpus` extra: fasttext-wheel, MIT)."""

    def __init__(self, model_path: Path) -> None:
        import fasttext  # the corpus extra

        self.model = fasttext.load_model(str(model_path))

    def top(self, text: str, k: int) -> list[tuple[str, float]]:
        # `.f.predict` skips fasttext's NumPy 2-incompatible wrapper; it returns (prob, label).
        pairs = self.model.f.predict(text.replace("\n", " "), k, 0.0, "strict")
        return [(str(label), float(prob)) for prob, label in pairs]


def load_glotlid(
    pin: TextToolPin, cache: Path, *, opener: Opener = _open, budget_s: float = DOWNLOAD_BUDGET_S
) -> FastTextLid:
    url = f"https://huggingface.co/{pin.repo_id}/resolve/{pin.revision}/{pin.file}"
    path = download(url, pin.sha256, cache / pin.name / pin.file, budget_s=budget_s, opener=opener)
    return FastTextLid(path)


# ───────────── building ─────────────


@dataclass
class Candidate:
    text: str
    meanings: list[str] = field(default_factory=list)
    p_nandi: float | None = None
    p_kipsigis: float | None = None
    top_label: str | None = None

    @property
    def likely_nandi(self) -> bool:
        return self.top_label == NANDI_LABEL

    def line_id(self, lang: str) -> str:
        return f"{lang}-usiu-{hashlib.sha256(self.text.encode()).hexdigest()[:10]}"


@dataclass
class BuildReport:
    lang: str
    pairs: int = 0
    not_utf8: int = 0
    out_of_range: int = 0
    with_digits: int = 0
    duplicates: int = 0
    in_eval_sets: int = 0
    in_content_or_scripts: int = 0
    candidates: int = 0
    written: int = 0
    likely_nandi_all: int = 0
    likely_nandi_written: int = 0
    ranked: bool = False
    ranking_note: str = ""
    path: Path | None = None

    def render(self) -> str:
        return "\n".join(
            [
                f"{self.pairs} corpus pairs ({self.not_utf8} rows not UTF-8, dropped)",
                f"left out: {self.out_of_range} not {MIN_WORDS}-{MAX_WORDS} words, "
                f"{self.with_digits} with digits, {self.duplicates} duplicates, "
                f"{self.in_eval_sets} in an eval set, {self.in_content_or_scripts} already in "
                "content/ or a studio script",
                f"{self.candidates} candidate sentences; "
                + (
                    f"GlotLID ranks {self.likely_nandi_all} as likely Nandi (top label niq)"
                    if self.ranked
                    else f"UNRANKED: {self.ranking_note}"
                ),
                f"wrote {self.written} lines (cap {CAP})"
                + (f", {self.likely_nandi_written} likely Nandi" if self.ranked else "")
                + (f" to {self.path}" if self.path else ""),
            ]
        )


def word_count(text: str) -> int:
    """Words with at least one letter (a lone "." in the corpus isn't a word)."""
    return sum(1 for token in text.split() if any(ch.isalpha() for ch in token))


def select_candidates(
    pairs: Sequence[tuple[str, str]],
    excluded_eval: set[str],
    excluded_other: set[str],
    report: BuildReport,
) -> list[Candidate]:
    by_key: dict[str, Candidate] = {}
    for kln, sw in pairs:
        words = word_count(kln)
        if not MIN_WORDS <= words <= MAX_WORDS:
            report.out_of_range += 1
            continue
        if any(ch.isdigit() for ch in kln) or any(ch in kln for ch in FORBIDDEN_IN_TEXT):
            report.with_digits += 1
            continue
        key = match_key(kln)
        if key in excluded_eval or match_key(sw) in excluded_eval:
            report.in_eval_sets += 1
            continue
        if key in excluded_other:
            report.in_content_or_scripts += 1
            continue
        found = by_key.get(key)
        if found is not None:
            report.duplicates += 1
            if sw not in found.meanings and len(found.meanings) < 2:
                found.meanings.append(sw)
            continue
        by_key[key] = Candidate(text=kln, meanings=[sw])
    return list(by_key.values())


def rank(candidates: list[Candidate], lid: LangId | None) -> list[Candidate]:
    if lid is None:
        return candidates
    for c in candidates:
        top = lid.top(c.text, TOP_K)
        probs = dict(top)
        c.p_nandi = probs.get(NANDI_LABEL, 0.0)
        c.p_kipsigis = probs.get(KIPSIGIS_LABEL, 0.0)
        c.top_label = top[0][0] if top else None
    # Stable: equal scores keep corpus order.
    return sorted(candidates, key=lambda c: -(c.p_nandi or 0.0))


def render_tsv(lang: str, lines: Sequence[Candidate], report: BuildReport, note: str) -> str:
    out = [
        f"# Generated by `python -m tamka_voices.studio build-corpus-script --lang {lang}` (R-13). "
        "Do not edit: re-run it. Edit a line's text in the studio instead (Edit text, then "
        "record): the edit is saved with your recordings, next to the corpus text.",
        f"# Source: {ATTRIBUTION}. Text as published (NFC, spaces collapsed); see "
        "NOTICE-USIU-corpus.md.",
        f"# Kept: Kalenjin sentences of {MIN_WORDS}-{MAX_WORDS} words, no digits, deduplicated "
        "(exact and normalised), none in any eval set, content/ or another studio script. "
        "gloss_sw is the corpus's Kiswahili side.",
        f"# {note}",
        f"# {report.written} of {report.candidates} candidates (cap {CAP}).",
        "\t".join(CORPUS_HEADER),
    ]
    for c in lines:
        score = "" if c.p_nandi is None else f"{c.p_nandi:.4f}"
        meaning = " / ".join(clean_text(m.replace("\t", " ")) for m in c.meanings)
        out.append("\t".join([c.line_id(lang), c.text, meaning, SOURCE_COLUMN, score]))
    return "\n".join(out) + "\n"


def build(
    paths: StudioPaths,
    lang: str,
    zip_bytes: bytes,
    lid: LangId | None,
    *,
    content_dir: Path = DEFAULT_CONTENT,
    eval_roots: Sequence[Path] = (),
    ranking_note: str = "",
    tool: TextToolPin | None = None,
    cap: int = CAP,
    write: bool = True,
    zip_sha256: str = ZIP_SHA256,
) -> BuildReport:
    report = BuildReport(lang=lang)
    pairs, report.not_utf8 = read_pairs(read_zip(zip_bytes, zip_sha256))
    report.pairs = len(pairs)
    excluded_eval = eval_texts(eval_roots)
    excluded_other = content_texts(content_dir) | script_texts(paths, FILE_NAME)
    candidates = select_candidates(pairs, excluded_eval, excluded_other, report)
    report.candidates = len(candidates)
    ranked = rank(candidates, lid)
    report.ranked = lid is not None
    report.ranking_note = ranking_note
    lines = ranked[:cap]
    report.written = len(lines)
    report.likely_nandi_all = sum(c.likely_nandi for c in ranked)
    report.likely_nandi_written = sum(c.likely_nandi for c in lines)
    if report.ranked and tool is not None:
        note = (
            f"Ranked by GlotLID ({tool.repo_id} {tool.file} @ {tool.revision[:12]}, Apache-2.0): "
            f"glotlid_niq = P(niq_Latn, Nandi), highest first; {report.likely_nandi_all} of "
            f"{report.candidates} candidates have Nandi as the top label."
        )
    elif report.ranked:
        note = "Ranked by P(Nandi), highest first."
    else:
        note = f"UNRANKED (corpus order): {ranking_note or 'no language-ID model'}."
    if write:
        target = paths.scripts / lang / FILE_NAME
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        part.write_text(render_tsv(lang, lines, report, note), encoding="utf-8")
        part.replace(target)
        report.path = target
    return report


def main(
    argv: Sequence[str],
    paths: StudioPaths,
    *,
    opener: Opener = _open,
    lid_loader: Callable[[TextToolPin, Path], LangId] | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tamka_voices.studio build-corpus-script",
        description="Nandi recording lines from the USIU Kalenjin-Kiswahili corpus (R-13).",
    )
    parser.add_argument("--lang", required=True, choices=["kln-nandi"])
    parser.add_argument("--zip", type=Path, help="a local copy of the pinned zip (else download)")
    parser.add_argument("--no-rank", action="store_true", help="skip GlotLID (corpus order)")
    parser.add_argument("--cap", type=int, default=CAP)
    parser.add_argument("--cache", type=Path, default=CACHE_DIR)
    parser.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    parser.add_argument("--content", type=Path, default=DEFAULT_CONTENT)
    parser.add_argument("--dry-run", action="store_true", help="only print the counts")
    args = parser.parse_args(list(argv))
    try:
        if args.zip is not None:
            zip_path = args.zip
        else:
            print(f"Fetching the pinned corpus zip from {ZIP_URL} ...")
            zip_path = download(ZIP_URL, ZIP_SHA256, args.cache / "usiu-v1.0.0.zip", opener=opener)
        zip_bytes = zip_path.read_bytes()
    except (CorpusError, OSError) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1

    lid: LangId | None = None
    tool: TextToolPin | None = None
    note = "--no-rank"
    if not args.no_rank:
        try:
            tool = load_lock(args.lock).text_tool(GLOTLID)
            print(f"Fetching GlotLID {tool.file} @ {tool.revision[:12]} ...")
            lid = (lid_loader or _default_loader(opener))(tool, args.cache)
        except (CorpusError, LockError, ImportError, OSError, ValueError) as exc:
            note = f"GlotLID not available ({exc})"
            print(f"GlotLID not available, writing the lines unranked: {exc}", file=sys.stderr)
            lid = None
    try:
        report = build(
            paths,
            args.lang,
            zip_bytes,
            lid,
            content_dir=args.content,
            eval_roots=(paths.evals, paths.evals.parent / "private"),
            ranking_note=note,
            tool=tool,
            cap=args.cap,
            write=not args.dry_run,
            zip_sha256=ZIP_SHA256,
        )
    except CorpusError as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1
    print(report.render())
    return 0


def _default_loader(opener: Opener) -> Callable[[TextToolPin, Path], LangId]:
    def load(pin: TextToolPin, cache: Path) -> LangId:
        return load_glotlid(pin, cache, opener=opener)

    return load
