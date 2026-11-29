"""`studio export-clips`: the owner's studio takes → a zip of native word clips for the app (R-11).

Owner, 2026-11-25: the studio takes may be published in Tamka as native word clips, credited to
the owner. This runs on the owner's Mac, reads the git-ignored recordings folder and writes one
zip; nothing is uploaded. The owner uploads the zip on `/admin/audio` ("Import studio
recordings"), where the server checks everything again (docs/05-API.md → Admin → Studio import).
Takes that aren't exported stay local, under the studio's rules (README → 8).

Per recorded line:

1. **The take.** The accepted take (`<id>.wav`); else the newest take still on disk
   (`<id>.take<N>.wav`). A line whose last event is a skip, a take that fails the WAV check
   (`wavcheck`), a take whose QC found clipping or no speech, and a take longer than
   `MAX_CLIP_SECONDS` (the app's limit for a recording) are left out.
2. **The word.** The script line's own reference (the first entry of its `source` column, e.g.
   `kln-nandi.chamgei`) if that is a lexeme id in `content/lexicon/<lang>.jsonl`; else an exact
   match of the text (NFC, whitespace collapsed) against exactly one lexeme. The take must say the
   word exactly as the lexicon writes it, and as the script read when it was recorded. Sentences,
   phrases that are no lexeme, and texts that match several words are listed as skipped.

No text is written or changed here: every text in the zip is the script's, which is the lexicon's.

**Corpus sentences (R-13).** A line of a corpus script (`30-corpus-candidates.tsv`) isn't a word:
it goes in the manifest's `sentences` list with the text the speaker read (their edited text, if
they edited it), the corpus text, `edited`, the Kiswahili meaning, the source and the GlotLID score.
The server turns each into a `pending_review` phrase (docs/05 → Studio import); nothing is ever
verified by the import.

The zip holds `manifest.json` and `clips/<line id>.wav` (the take's bytes, unchanged). The manifest
(`FORMAT`): speaker, language, export time, the studio consent record, and per clip the lexeme id,
text, script line id, take number and file, sha256, duration, sample rate and QC warnings; per
sentence the same plus the corpus fields; plus the skipped lines and why. Sentences take room
(about 0.5 MB per 5 s at 48 kHz), so an export bigger than `PART_BYTES` is split into numbered
zips (`...-1.zip`, `...-2.zip`), each with its own manifest; upload them one after another.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tamka_voices.studio import StudioPaths
from tamka_voices.studio.scripts import apply_edits, clean_text, eval_exclusions, load_script
from tamka_voices.studio.store import Store, StoreError, check_lang, check_speaker
from tamka_voices.studio.wavcheck import WavError, parse_wav

FORMAT = "tamka-studio-clips/2"  # /2 (R-13) adds `sentences`; the server reads /1 and /2
PART_BYTES = 56 * 1024 * 1024  # the server takes zips up to 64 MB
# The app refuses a recording over 15 s (apps/api tamka.voice.transcode.MAX_SECONDS).
MAX_CLIP_SECONDS = 15.0
# QC warnings that make a take unusable as a learner clip (the others are kept and listed).
FAILED_CHECKS = ("clipping", "no_speech")


class ExportError(ValueError):
    """The export can't run at all (no consent, unknown speaker or language)."""


@dataclass(frozen=True)
class Lexeme:
    id: str
    text: str  # NFC, whitespace collapsed
    trust: str


@dataclass
class ExportReport:
    speaker: str
    lang: str
    clips: list[dict[str, Any]] = field(default_factory=list)
    sentences: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    out: Path | None = None
    parts: list[Path] = field(default_factory=list)

    def manifest(
        self,
        consent: dict[str, Any] | None,
        clips: list[dict[str, Any]] | None = None,
        sentences: list[dict[str, Any]] | None = None,
        part: tuple[int, int] = (1, 1),
    ) -> dict[str, Any]:
        return {
            "format": FORMAT,
            "speaker": self.speaker,
            "lang": self.lang,
            "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "part": {"n": part[0], "of": part[1]},
            "consent": consent,
            "clips": self.clips if clips is None else clips,
            "sentences": self.sentences if sentences is None else sentences,
            "skipped": self.skipped if part[0] == 1 else [],
        }

    def render(self) -> str:
        seconds = sum(float(c["duration_s"]) for c in self.clips)
        verified = sum(1 for c in self.clips if c.get("lexeme_trust") == "verified")
        sentence_s = sum(float(c["duration_s"]) for c in self.sentences)
        edited = sum(1 for c in self.sentences if c.get("edited"))
        lines = [
            f"{self.speaker} / {self.lang}: {len(self.clips)} word clips "
            f"({seconds / 60:.1f} min; {verified} of the words verified, the rest play once "
            f"a reviewer verifies them), {len(self.sentences)} corpus sentences "
            f"({sentence_s / 60:.1f} min, {edited} edited; each becomes a pending phrase for "
            f"review), {len(self.skipped)} lines skipped",
        ]
        if self.skipped:
            lines.append("Skipped (not in the zip):")
            for s in self.skipped:
                lines.append(f"  {s['line_id']}  {s['text']!r}: {s['reason']}")
        if len(self.parts) > 1:
            for part in self.parts:
                lines.append(f"Wrote {part}")
            lines.append(
                f"Upload all {len(self.parts)} zips on /admin/audio → Import studio recordings, "
                "one after another."
            )
        elif self.out is not None:
            lines.append(f"Wrote {self.out}")
            lines.append("Upload it on /admin/audio → Import studio recordings.")
        return "\n".join(lines)


def load_lexicon(path: Path) -> dict[str, Lexeme]:
    out: dict[str, Lexeme] = {}
    if not path.is_file():
        return out
    for raw in path.read_text("utf-8").splitlines():
        if not raw.strip():
            continue
        row = json.loads(raw)
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            text = row.get("text")
            out[row["id"]] = Lexeme(
                row["id"], clean_text(text if isinstance(text, str) else ""), str(row.get("trust"))
            )
    return out


def _take_file(store: Store, speaker: str, lang: str, line_id: str, record: dict[str, Any]) -> Path:
    take = record.get("take")
    accepted = record.get("accepted") is True
    return store.wav_path(speaker, lang, line_id, None if accepted else int(take or 0))


def pick_take(
    store: Store, speaker: str, lang: str, line_id: str, records: list[dict[str, Any]]
) -> tuple[dict[str, Any] | None, Path | None, str | None]:
    """(take record, its file, None) or (None, None, why there is none)."""
    events = [r for r in records if r.get("id") == line_id]
    if events and events[-1].get("event") == "skip":
        return None, None, f"skipped in the studio ({events[-1].get('reason', 'no reason')})"
    takes = [r for r in events if r.get("event") == "take"]
    accepted = [r for r in takes if r.get("accepted") is True]
    for record in accepted[-1:] + sorted(takes, key=lambda r: int(r.get("take") or 0))[::-1]:
        path = _take_file(store, speaker, lang, line_id, record)
        if path.is_file():
            return record, path, None
    return None, None, "no take file on disk"


def map_lexeme(
    text: str, source: str, lexicon: dict[str, Lexeme], by_text: dict[str, list[str]]
) -> tuple[Lexeme | None, str | None]:
    """The one word this line says (by its own reference, else its exact text), or why not."""
    ref = source.split(",", 1)[0].strip()
    if ref in lexicon:
        word = lexicon[ref]
        if word.text != text:
            return None, f"the lexicon now writes {ref} as {word.text!r}; record it again"
        return word, None
    hits = by_text.get(text, [])
    if len(hits) == 1:
        return lexicon[hits[0]], None
    if len(hits) > 1:
        return None, f"the text matches {len(hits)} words ({', '.join(sorted(hits))})"
    return None, "not a single word in the lexicon (a sentence or phrase)"


def export_clips(
    paths: StudioPaths,
    speaker: str,
    lang: str,
    out: Path | None,
    *,
    dry_run: bool = False,
    part_bytes: int = PART_BYTES,
) -> ExportReport:
    store = Store(paths.recordings)
    try:
        check_speaker(speaker)
        check_lang(lang)
    except StoreError as exc:
        raise ExportError(str(exc)) from exc
    if not store.lang_dir(speaker, lang).is_dir():
        raise ExportError(f"no recordings for {speaker} in {lang}")
    if not store.has_consent(speaker):
        raise ExportError(f"{speaker} has no studio consent on file")
    consent = store.consent(speaker)
    exclusions = eval_exclusions(paths.evals)
    script = apply_edits(
        load_script(paths.scripts, lang, exclusions), store.edits(speaker, lang), exclusions
    )
    lexicon = load_lexicon(paths.lexicon / f"{lang}.jsonl")
    by_text: dict[str, list[str]] = {}
    for entry in lexicon.values():
        by_text.setdefault(entry.text, []).append(entry.id)

    records = store.records(speaker, lang)
    wav_dir = store.lang_dir(speaker, lang) / "wav"
    # Lines with a take (a skip alone has no audio to list).
    recorded = {
        r["id"] for r in records if r.get("event") == "take" and isinstance(r.get("id"), str)
    }
    if wav_dir.is_dir():
        recorded |= {p.name.split(".", 1)[0] for p in wav_dir.glob("*.wav")}

    report = ExportReport(speaker=speaker, lang=lang)
    used: dict[str, str] = {}  # lexeme id → the line exported for it
    files: list[tuple[str, Path]] = []
    for line_id in sorted(recorded):
        line = script.get(line_id)
        text = (
            line.text
            if line is not None
            else next((str(r.get("text", "")) for r in records if r.get("id") == line_id), "")
        )

        def skip(reason: str, line_id: str = line_id, text: str = text) -> None:
            report.skipped.append({"line_id": line_id, "text": text, "reason": reason})

        if line is None:
            skip("not in the script any more")
            continue
        if line.excluded:
            skip(f"can't be used: {line.excluded}")
            continue
        record, path, why = pick_take(store, speaker, lang, line_id, records)
        if record is None or path is None:
            skip(why or "no take")
            continue
        if clean_text(str(record.get("text", ""))) != line.text:
            skip("the script line changed after this take; record it again")
            continue
        warnings = [str(w) for w in record.get("warnings") or []]
        failed = [w for w in FAILED_CHECKS if w in warnings]
        if failed:
            skip(f"the take failed its check ({', '.join(failed)}); record it again")
            continue
        data = path.read_bytes()
        try:
            pcm = parse_wav(data)
        except WavError as exc:
            skip(f"the take failed the WAV check: {exc}")
            continue
        if pcm.seconds > MAX_CLIP_SECONDS:
            skip(f"{pcm.seconds:.1f} s; the app takes clips up to {MAX_CLIP_SECONDS:.0f} s")
            continue
        if line.corpus:
            name = f"clips/{line_id}.wav"
            files.append((name, path))
            report.sentences.append(
                {
                    "line_id": line_id,
                    "text": line.text,
                    "corpus_text": line.original_text or line.text,
                    "edited": line.original_text is not None,
                    "gloss_sw": line.gloss_sw,
                    "source": line.source,
                    "glotlid_niq": line.score,
                    "take": record.get("take"),
                    "take_file": path.name,
                    "file": name,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "bytes": len(data),
                    "duration_s": round(pcm.seconds, 3),
                    "sample_rate": pcm.rate,
                    "qc_warnings": warnings,
                    "recorded_at": record.get("timestamp"),
                }
            )
            continue
        word, why = map_lexeme(line.text, line.source, lexicon, by_text)
        if word is None:
            skip(why or "no word")
            continue
        if word.id in used:
            skip(f"the same word as line {used[word.id]}")
            continue
        used[word.id] = line_id
        name = f"clips/{line_id}.wav"
        files.append((name, path))
        report.clips.append(
            {
                "lexeme_id": word.id,
                "lexeme_trust": word.trust,
                "text": line.text,
                "line_id": line_id,
                "take": record.get("take"),
                "take_file": path.name,
                "file": name,
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
                "duration_s": round(pcm.seconds, 3),
                "sample_rate": pcm.rate,
                "qc_warnings": warnings,
                "recorded_at": record.get("timestamp"),
            }
        )

    if dry_run:
        return report
    target = out or store.lang_dir(speaker, lang) / (
        f"clips-export-{datetime.now(UTC):%Y%m%d-%H%M%S}.zip"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    groups = split_parts(report, part_bytes)
    paths_by_name = dict(files)
    for n, (clips, sentences) in enumerate(groups, 1):
        out_path = (
            target if len(groups) == 1 else target.with_name(f"{target.stem}-{n}{target.suffix}")
        )
        manifest = report.manifest(consent, clips, sentences, (n, len(groups)))
        part = out_path.with_name(out_path.name + ".part")
        with zipfile.ZipFile(part, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            body = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
            zf.writestr("manifest.json", body)
            for item in clips + sentences:
                zf.write(paths_by_name[item["file"]], item["file"])
        part.replace(out_path)
        report.parts.append(out_path)
    report.out = report.parts[0]
    return report


def split_parts(
    report: ExportReport, part_bytes: int = PART_BYTES
) -> list[tuple[list[dict[str, Any]], list[dict[str, Any]]]]:
    """(clips, sentences) per zip: words first, then sentences, each zip under `part_bytes`."""
    groups: list[tuple[list[dict[str, Any]], list[dict[str, Any]]]] = [([], [])]
    size = 0
    for kind, entries in ((0, report.clips), (1, report.sentences)):
        for row in entries:
            n = int(row["bytes"])
            if size + n > part_bytes and (groups[-1][0] or groups[-1][1]):
                groups.append(([], []))
                size = 0
            groups[-1][kind].append(row)
            size += n
    return groups


def main(argv: Sequence[str], paths: StudioPaths) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(
        prog="python -m tamka_voices.studio export-clips",
        description="Zip a speaker's word takes as native clips for /admin/audio (R-11).",
    )
    parser.add_argument("--speaker", required=True)
    parser.add_argument("--lang", required=True)
    parser.add_argument(
        "--out", type=Path, help="the zip to write (default: in the speaker's git-ignored folder)"
    )
    parser.add_argument("--dry-run", action="store_true", help="only print what would be exported")
    parser.add_argument(
        "--recordings", type=Path, help=f"the recordings folder (default: {paths.recordings})"
    )
    args = parser.parse_args(list(argv))
    if args.recordings is not None:
        paths = replace(paths, recordings=args.recordings)
    try:
        report = export_clips(paths, args.speaker, args.lang, args.out, dry_run=args.dry_run)
    except ExportError as exc:
        print(f"Not exported: {exc}", file=sys.stderr)
        return 1
    print(report.render())
    return 0
