"""Script files: what the speaker reads, one line at a time.

`scripts/<lang>/*.tsv`, read in file-name order (`00-verified-lessons.tsv` first, then the owner's
`10-owner-*.tsv`). Each file: optional `#` comment lines, then the header
`id<TAB>text<TAB>gloss_en<TAB>source`, then one line per row.

**Corpus files** (R-13, `30-corpus-candidates.tsv`, written by `build-corpus-script`) have the
header `id<TAB>text<TAB>gloss_sw<TAB>source<TAB>glotlid_niq`: the Kiswahili side of the corpus
pair is shown as the meaning, and the last column is GlotLID's P(Nandi) (empty if unranked).
Their lines are `corpus` lines: the page offers "Edit text, then record" and the skip reasons
`not_nandi` / `wrong` / `unnatural` (saved as dialect labels, `store.LABEL_REASONS`).

Problems (a bad id, a missing column, a duplicate) are reported, not fatal: the page and the
report list them and the bad row is left out.

**Eval-set exclusion.** The Nandi clean eval set (docs/06 §8.2, plan step P6) must never be
trained on. If any `evals/sets/*kln-nandi*/clean*` file exists, every text in it (`src` and
every `refs` entry of each JSONL line; a non-JSON line counts as a text as a whole) is a
forbidden text, in every studio language. A script line whose text matches one (compared
NFC, case-folded, without punctuation, spaces collapsed) is marked `excluded`: the page shows
it greyed out and the server refuses takes for it.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path

HEADER = ("id", "text", "gloss_en", "source")
CORPUS_HEADER = ("id", "text", "gloss_sw", "source", "glotlid_niq")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
# Characters that would break metadata.csv (`id|text|normalized_text`) or the TSV itself.
FORBIDDEN_IN_TEXT = ("|", "\t", "\n", "\r")
# Placeholder marks: "Jina langu ni …" is a frame, not a sentence. Flagged, never dropped: the
# owner decides whether to record it as written, skip it, or write a full sentence instead.
PLACEHOLDER_MARKS = ("…", "...", "___")


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def clean_text(text: str) -> str:
    """NFC, trimmed, inner whitespace collapsed to one space."""
    return " ".join(nfc(text).split())


def match_key(text: str) -> str:
    """How eval-set texts are compared: NFC, case-folded, no punctuation, spaces collapsed."""
    folded = nfc(text).casefold()
    kept = "".join(" " if unicodedata.category(ch).startswith("P") else ch for ch in folded)
    return " ".join(kept.split())


def line_flags(text: str) -> tuple[str, ...]:
    flags: list[str] = []
    if any(mark in text for mark in PLACEHOLDER_MARKS):
        flags.append("placeholder")
    return tuple(flags)


@dataclass(frozen=True)
class ScriptLine:
    id: str
    lang: str
    text: str  # NFC, whitespace collapsed
    gloss_en: str
    source: str
    file: str  # the TSV it came from (file name only)
    flags: tuple[str, ...] = ()
    excluded: str | None = None  # why it must not be recorded, or None
    gloss_sw: str = ""  # corpus lines: the Kiswahili side of the pair, shown as the meaning
    score: float | None = None  # corpus lines: GlotLID P(Nandi), None if unranked
    corpus: bool = False  # a line of a corpus file (CORPUS_HEADER)
    original_text: str | None = None  # set when the speaker edited the text (store.edits)

    def to_json(self) -> dict[str, object]:
        return {
            "id": self.id,
            "text": self.text,
            "gloss_en": self.gloss_en,
            "source": self.source,
            "file": self.file,
            "flags": list(self.flags),
            "excluded": self.excluded,
            "gloss_sw": self.gloss_sw,
            "score": self.score,
            "corpus": self.corpus,
            "original_text": self.original_text,
        }


@dataclass
class Script:
    lang: str
    lines: list[ScriptLine] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def get(self, line_id: str) -> ScriptLine | None:
        for line in self.lines:
            if line.id == line_id:
                return line
        return None

    @property
    def recordable(self) -> list[ScriptLine]:
        return [line for line in self.lines if line.excluded is None]


def eval_exclusions(evals_dir: Path) -> dict[str, str]:
    """match_key(text) → "file:line id" for every text in a Nandi clean eval set."""
    out: dict[str, str] = {}
    if not evals_dir.is_dir():
        return out
    for set_dir in sorted(evals_dir.glob("*kln-nandi*")):
        if not set_dir.is_dir():
            continue
        for path in sorted(set_dir.glob("clean*")):
            if not path.is_file():
                continue
            rel = f"{set_dir.name}/{path.name}"
            for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if not raw.strip():
                    continue
                texts: list[str] = []
                label = f"{rel}:{n}"
                try:
                    row = json.loads(raw)
                except json.JSONDecodeError:
                    row = None
                if isinstance(row, dict):
                    label = f"{rel}:{row.get('id', n)}"
                    if isinstance(row.get("src"), str):
                        texts.append(row["src"])
                    refs = row.get("refs")
                    if isinstance(refs, list):
                        texts += [r for r in refs if isinstance(r, str)]
                else:
                    texts.append(raw)
                for text in texts:
                    key = match_key(text)
                    if key:
                        out.setdefault(key, label)
    return out


def _score(raw: str) -> float | None:
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if 0.0 <= value <= 1.0 else None


def _read_file(path: Path, lang: str) -> tuple[list[ScriptLine], list[str]]:
    lines: list[ScriptLine] = []
    problems: list[str] = []
    header: tuple[str, ...] | None = None
    for n, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        where = f"{lang}/{path.name}:{n}"
        if not raw.strip() or raw.startswith("#"):
            continue
        cols = raw.split("\t")
        if header is None:
            got = tuple(c.strip() for c in cols)
            if got not in (HEADER, CORPUS_HEADER):
                problems.append(f"{where}: the first row must be the header {'<TAB>'.join(HEADER)}")
                return [], problems
            header = got
            continue
        if len(cols) != len(header):
            problems.append(f"{where}: {len(cols)} columns, expected {len(header)} (tab-separated)")
            continue
        corpus = header == CORPUS_HEADER
        if corpus:
            line_id, text, gloss_sw, source, score = (c.strip() for c in cols)
            gloss = ""
        else:
            line_id, text, gloss, source = (c.strip() for c in cols)
            gloss_sw, score = "", ""
        if not ID_RE.match(line_id):
            problems.append(f"{where}: id {line_id!r} must be letters, digits, '.', '_' or '-'")
            continue
        if any(ch in text for ch in FORBIDDEN_IN_TEXT):
            problems.append(f"{where}: text may not contain '|'")
            continue
        text = clean_text(text)
        if not text:
            problems.append(f"{where}: empty text")
            continue
        lines.append(
            ScriptLine(
                id=line_id,
                lang=lang,
                text=text,
                gloss_en=clean_text(gloss),
                source=source,
                file=path.name,
                flags=line_flags(text),
                gloss_sw=clean_text(gloss_sw),
                score=_score(score) if corpus else None,
                corpus=corpus,
            )
        )
    if header is None:
        problems.append(f"{lang}/{path.name}: no header row")
    return lines, problems


def load_script(scripts_dir: Path, lang: str, exclusions: dict[str, str]) -> Script:
    """Every line for one language, in file then row order; ids and texts unique."""
    script = Script(lang=lang)
    seen_ids: set[str] = set()
    seen_texts: dict[str, str] = {}
    lang_dir = scripts_dir / lang
    if not lang_dir.is_dir():
        return script
    for path in sorted(lang_dir.glob("*.tsv")):
        lines, problems = _read_file(path, lang)
        script.problems += problems
        for line in lines:
            if seen_texts.get(line.text) == line.id:
                # The same line in two files (a word verified through the owner verification file
                # is in 00-verified-lessons.tsv too): one line, one recording; not a problem.
                continue
            if line.id in seen_ids:
                script.problems.append(f"{lang}/{line.file}: duplicate id {line.id!r} left out")
                continue
            if line.text in seen_texts:
                script.problems.append(
                    f"{lang}/{line.file}: {line.id!r} repeats the text of "
                    f"{seen_texts[line.text]!r}; left out"
                )
                continue
            seen_ids.add(line.id)
            seen_texts[line.text] = line.id
            hit = exclusions.get(match_key(line.text))
            if hit is not None:
                line = replace(line, excluded=f"in the Nandi clean eval set ({hit})")
            script.lines.append(line)
    return script


def apply_edits(script: Script, edits: dict[str, str], exclusions: dict[str, str]) -> Script:
    """The script as one speaker reads it: corpus lines they edited carry their text, with the
    corpus text in `original_text` (R-13). An edited text is checked against the eval sets too."""
    if not edits:
        return script
    out = Script(lang=script.lang, problems=list(script.problems))
    for line in script.lines:
        text = edits.get(line.id)
        if text is not None and line.corpus and text != line.text:
            hit = exclusions.get(match_key(text))
            line = replace(
                line,
                text=text,
                original_text=line.text,
                flags=line_flags(text),
                excluded=line.excluded
                or (f"in the Nandi clean eval set ({hit})" if hit is not None else None),
            )
        out.lines.append(line)
    return out
