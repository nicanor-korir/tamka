"""Own-voice dataset: the owner's accepted studio takes, checked, cleaned and split for training.

    python -m tamka_voices.dataset build --speaker <id> --lang sw            # writes the dataset
    python -m tamka_voices.dataset build --speaker <id> --lang sw --check    # report only

Runs on the Mac (standard library only); only the finished dataset goes to the GPU machine.

Reads (nothing leaves the machine):
    studio/recordings/<speaker>/consent.json        must agree to TTS training
    studio/recordings/<speaker>/<lang>/takes.jsonl  which take was accepted for each line
    studio/recordings/<speaker>/<lang>/wav/<id>.wav the accepted takes
    studio/scripts/<lang>/*.tsv                      the current script: line id → text
    content/                                         the course lexicon, for the coverage report

Every accepted take is checked against the rules in `configs/finetune.<lang>.yaml` → `dataset`:
16-bit mono PCM at `min_sample_rate` or more, no clipping, speech found, signal-to-noise ratio,
the text NFC and still the script's text for that line id (a changed line must be re-recorded),
not flagged (placeholders) and no digits, then silence-trimmed to `trim_pad_s` around the speech,
loudness-normalised (speech RMS to `target_speech_dbfs`, peak at most `peak_ceiling_dbfs`) and
checked against the duration bounds. Lines are split into train / val / test by a seeded hash of
the line id, so a line's split never changes when more lines are recorded.

Writes out/datasets/<speaker>/<lang>/ (git-ignored):
    wavs/<id>.wav            the cleaned clip (16-bit mono, at the take's own rate)
    manifest.jsonl           one row per clip: text, split, sha256, seconds, levels, warnings
    rejected.jsonl           every take left out, with the reason
    datacard.json, DATACARD.md   minutes, lines, splits, rejections, consent, rules, and which
                                 course words and letters the training lines cover

Below `min_minutes` of usable speech it refuses (exit 3) with how much more to record, writes only
the data card and removes any older manifest, so a stale dataset can't be trained on.
"""

from __future__ import annotations

import argparse
import array
import dataclasses
import hashlib
import itertools
import json
import math
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tamka_voices import DEFAULT_CONTENT, DEFAULT_OUT
from tamka_voices.audio import read_pcm16, write_pcm16
from tamka_voices.content import is_verified, nfc, verified_targets
from tamka_voices.ftconfig import (
    ConfigError,
    DatasetRules,
    FinetuneConfig,
    SplitRules,
    default_config_path,
    load_config,
)
from tamka_voices.studio import LANGS, StudioPaths
from tamka_voices.studio.qc import THRESHOLDS, Qc, analyse
from tamka_voices.studio.scripts import ScriptLine, eval_exclusions, load_script, match_key
from tamka_voices.studio.store import REQUIRED_CONSENT, Store, StoreError

SPLITS = ("train", "val", "test")
EXIT_OK, EXIT_ERROR, EXIT_TOO_LITTLE = 0, 2, 3
# A line of about this length is a 6-10 word sentence; used to say how many lines to record.
TYPICAL_LINE_SECONDS = 4.0

REASONS = {
    "not_in_script": "the line id is no longer in the script",
    "eval_set": "the line is in the Nandi clean eval set (never trained on)",
    "text_changed": "the script text changed since the take was recorded: re-record it",
    "flagged": "the line is flagged (e.g. a placeholder), so the audio isn't the text",
    "digits": "the text has digits: write numbers as words and re-record",
    "missing_file": "the accepted take's WAV file is missing",
    "bad_wav": "not a 16-bit mono PCM WAV",
    "low_sample_rate": "recorded below the minimum sample rate",
    "clipping": "clipped samples: re-record with the gain down",
    "no_speech": "no speech found",
    "noisy": "signal-to-noise ratio below the minimum",
    "too_short": "shorter than the minimum after trimming",
    "too_long": "longer than the maximum after trimming (Dia's context)",
}


class DatasetError(RuntimeError):
    """The dataset can't be built at all (no consent, no recordings)."""


class Rejected(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Paths:
    studio: StudioPaths = field(default_factory=StudioPaths)
    content: Path = DEFAULT_CONTENT
    out_root: Path = DEFAULT_OUT / "datasets"

    def out(self, speaker: str, lang: str) -> Path:
        return self.out_root / speaker / lang


@dataclass
class Prepared:
    samples: array.array[int]
    rate: int
    seconds: float
    speech_s: float
    gain_db: float
    peak_dbfs: float
    speech_dbfs: float
    snr_db: float
    trimmed_lead_s: float
    trimmed_tail_s: float


@dataclass
class BuildResult:
    out_dir: Path
    ready: bool
    clips: list[dict[str, Any]]
    rejected: list[dict[str, Any]]
    card: dict[str, Any]
    message: str
    written: bool = False
    exit_code: int = EXIT_OK
    reused: int = 0
    log: list[str] = field(default_factory=list)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _db(value: float) -> float:
    return 20 * math.log10(value / 32768.0) if value > 0 else -120.0


def processing_key(rules: DatasetRules) -> str:
    """What decides a cleaned clip (not the split or the minimum), so unchanged takes are reused."""
    keep = {
        k: v
        for k, v in dataclasses.asdict(rules).items()
        if k not in ("split", "min_minutes", "recommended_minutes", "exclude_flags")
    }
    keep["clip_level"] = THRESHOLDS["clip_level"]
    return sha256_bytes(json.dumps(keep, sort_keys=True).encode())


def _trim_bounds(qc: Qc, n: int, rate: int, pad_s: float) -> tuple[int, int]:
    """Sample range of the speech with `pad_s` of silence kept on each side."""
    start = max(0, round((qc.leading_silence_s - pad_s) * rate))
    end = min(n, round((qc.duration_s - qc.trailing_silence_s + pad_s) * rate))
    return start, end


def _gain_db(speech_dbfs: float, peak_dbfs: float, rules: DatasetRules) -> float:
    """Speech RMS to the target, unless the peak would pass the ceiling."""
    return min(rules.target_speech_dbfs - speech_dbfs, rules.peak_ceiling_dbfs - peak_dbfs)


def apply_gain(samples: array.array[int], gain_db: float) -> array.array[int]:
    factor = 10 ** (gain_db / 20)
    return array.array("h", (max(-32767, min(32767, round(s * factor))) for s in samples))


def clean_for_listening(
    samples: array.array[int], rate: int, text: str, rules: DatasetRules
) -> tuple[array.array[int], float]:
    """Trim and level a clip the way the dataset was (no rejections): synthetic clips and real
    takes then differ only in the voice, not in silence or loudness. (clip, speech seconds)."""
    if not samples:
        return array.array("h", samples), 0.0
    qc = analyse(samples, rate, text)
    if "no_speech" in qc.warnings:
        return array.array("h", samples), 0.0
    start, end = _trim_bounds(qc, len(samples), rate, rules.trim_pad_s)
    trimmed = samples[start:end]
    peak_dbfs = _db(max(max(trimmed), -min(trimmed)))
    return apply_gain(trimmed, _gain_db(qc.speech_dbfs, peak_dbfs, rules)), qc.speech_s


def prepare(samples: array.array[int], rate: int, text: str, rules: DatasetRules) -> Prepared:
    """Check one take and return it trimmed and loudness-normalised. Raises `Rejected`."""
    if rate < rules.min_sample_rate:
        raise Rejected("low_sample_rate", f"{rate} Hz < {rules.min_sample_rate} Hz")
    if not samples:
        raise Rejected("no_speech", "empty file")
    clip = int(THRESHOLDS["clip_level"])
    if max(samples) >= clip or min(samples) <= -clip:  # C-speed pre-check, then count
        clipped = sum(1 for s in samples if s >= clip or s <= -clip)
        if clipped > rules.max_clipped_samples:
            raise Rejected("clipping", f"{clipped} clipped samples")
    qc = analyse(samples, rate, text)
    if "no_speech" in qc.warnings:
        raise Rejected("no_speech")
    if qc.snr_db < rules.min_snr_db:
        raise Rejected("noisy", f"SNR {qc.snr_db:.1f} dB < {rules.min_snr_db:.0f} dB")
    n = len(samples)
    start, end = _trim_bounds(qc, n, rate, rules.trim_pad_s)
    trimmed = samples[start:end]
    seconds = len(trimmed) / rate
    if seconds < rules.min_seconds:
        raise Rejected("too_short", f"{seconds:.2f} s < {rules.min_seconds} s")
    if seconds > rules.max_seconds:
        raise Rejected("too_long", f"{seconds:.2f} s > {rules.max_seconds} s")
    peak_dbfs = _db(max(max(trimmed), -min(trimmed)))
    gain_db = _gain_db(qc.speech_dbfs, peak_dbfs, rules)
    out = apply_gain(trimmed, gain_db)
    return Prepared(
        samples=out,
        rate=rate,
        seconds=seconds,
        speech_s=qc.speech_s,
        gain_db=gain_db,
        peak_dbfs=peak_dbfs + gain_db,
        speech_dbfs=qc.speech_dbfs + gain_db,
        snr_db=qc.snr_db,
        trimmed_lead_s=start / rate,
        trimmed_tail_s=(n - end) / rate,
    )


def unit_hash(seed: int, line_id: str) -> float:
    """A number in [0, 1) from the seed and the line id only."""
    digest = hashlib.sha256(f"{seed}:{line_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def assign_splits(line_ids: Iterable[str], rules: SplitRules) -> dict[str, str]:
    """train / val / test per line id, from a seeded hash of the id.

    A line is `test` when its hash is below `test_fraction`, `val` when below
    `test_fraction + val_fraction`, else `train`, so adding lines never moves an existing one.
    While a split is under its minimum (small datasets), the train lines with the lowest hashes
    top it up, never leaving train with less than half of the lines.
    """
    ids = sorted(set(line_ids))
    u = {i: unit_hash(rules.seed, i) for i in ids}
    split = {}
    for i in ids:
        if u[i] < rules.test_fraction:
            split[i] = "test"
        elif u[i] < rules.test_fraction + rules.val_fraction:
            split[i] = "val"
        else:
            split[i] = "train"
    spare = len(ids) // 2 - sum(1 for s in split.values() if s != "train")
    pool = sorted((i for i in ids if split[i] == "train"), key=lambda i: (u[i], i))
    for name, minimum in (("test", rules.min_test_lines), ("val", rules.min_val_lines)):
        need = minimum - sum(1 for s in split.values() if s == name)
        while need > 0 and spare > 0 and pool:
            split[pool.pop(0)] = name
            need -= 1
            spare -= 1
    return split


def _tokens(text: str) -> list[str]:
    return match_key(text).split()


def _contains(haystack: Sequence[str], needle: Sequence[str]) -> bool:
    if not needle or len(needle) > len(haystack):
        return False
    width = len(needle)
    return any(
        list(haystack[i : i + width]) == list(needle) for i in range(len(haystack) - width + 1)
    )


def _letters(text: str) -> set[str]:
    return {ch for ch in nfc(text).casefold() if ch.isalpha()}


def _letter_pairs(text: str) -> Counter[str]:
    pairs: Counter[str] = Counter()
    for word in match_key(text).split():
        letters = [ch for ch in word if ch.isalpha() or ch == "'"]
        for a, b in itertools.pairwise(letters):
            pairs[a + b] += 1
    return pairs


def _lexicon(content_dir: Path, lang: str) -> list[dict[str, Any]]:
    path = content_dir / "lexicon" / f"{lang}.jsonl"
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
    return [r for r in rows if isinstance(r.get("text"), str) and r.get("trust") != "rejected"]


def coverage(clips: Sequence[dict[str, Any]], content_dir: Path, lang: str) -> dict[str, Any]:
    """Which course words and letters the training lines cover (train split only)."""
    train = [c for c in clips if c["split"] == "train"]
    by_text = {c["text"]: c for c in clips}
    train_tokens = [_tokens(c["text"]) for c in train]
    verified = verified_targets(content_dir, [lang])
    words: list[dict[str, Any]] = []
    for target in verified:
        own = by_text.get(target.text)
        if own is not None:
            status, split = "own_line", own["split"]
        elif any(_contains(t, _tokens(target.text)) for t in train_tokens):
            status, split = "in_sentence", "train"
        else:
            status, split = "not_recorded", None
        words.append(
            {"text": target.text, "sources": target.sources, "status": status, "split": split}
        )
    lexicon = _lexicon(content_dir, lang)
    by_trust: dict[str, Counter[str]] = {}
    for entry in lexicon:
        # Verified = trust verified and signed (content.is_verified); anything else is pending.
        trust = "verified" if is_verified(entry) else "pending_review"
        text = nfc(entry["text"]).strip()
        own = by_text.get(text)
        if own is not None and own["split"] == "train":
            state = "own_line"
        elif any(_contains(t, _tokens(text)) for t in train_tokens):
            state = "in_sentence"
        else:
            state = "not_covered"
        by_trust.setdefault(trust, Counter())[state] += 1
    course_texts = [nfc(e["text"]) for e in lexicon] + [t.text for t in verified]
    course_letters = set().union(*(_letters(t) for t in course_texts)) if course_texts else set()
    train_letters = set().union(*(_letters(c["text"]) for c in train)) if train else set()
    course_pairs: Counter[str] = Counter()
    for t in course_texts:
        course_pairs.update(_letter_pairs(t))
    train_pairs: Counter[str] = Counter()
    for c in train:
        train_pairs.update(_letter_pairs(c["text"]))
    missing_pairs = [p for p, _ in course_pairs.most_common() if p not in train_pairs]
    return {
        "verified_words": words,
        "lexicon": {k: dict(sorted(v.items())) for k, v in sorted(by_trust.items())},
        "characters": {
            "course": sorted(course_letters),
            "train": sorted(train_letters),
            "missing": sorted(course_letters - train_letters),
        },
        "letter_pairs": {
            "note": "spelling-based stand-in for sounds; no phoneme inventory is assumed",
            "course": len(course_pairs),
            "covered": len(course_pairs) - len(missing_pairs),
            "share": round(1 - len(missing_pairs) / len(course_pairs), 3) if course_pairs else None,
            "missing_most_common": missing_pairs[:40],
        },
    }


def _accepted_takes(store: Store, speaker: str, lang: str) -> list[dict[str, Any]]:
    """The accepted take record per line id (the studio keeps one accepted take per line)."""
    out: dict[str, dict[str, Any]] = {}
    for line_id, entry in store.line_status(speaker, lang).items():
        if entry["accepted"] is not None:
            out[line_id] = entry["accepted"]
    return [out[k] for k in sorted(out)]


def _check_line(record: dict[str, Any], line: ScriptLine | None, rules: DatasetRules) -> None:
    if line is None:
        raise Rejected("not_in_script")
    if line.excluded:
        raise Rejected("eval_set", line.excluded)
    if nfc(" ".join(str(record.get("text", "")).split())) != line.text:
        raise Rejected("text_changed", f"recorded {record.get('text')!r}, script {line.text!r}")
    flagged = sorted(set(line.flags) & set(rules.exclude_flags))
    if flagged:
        raise Rejected("flagged", ", ".join(flagged))
    if rules.refuse_digits and any(ch.isdigit() for ch in line.text):
        raise Rejected("digits")


def minimum_message(lang: str, minutes: float, lines: int, rules: DatasetRules) -> str:
    name = LANGS[lang]["name"]
    short = max(0.0, rules.min_minutes - minutes)
    more_lines = math.ceil(short * 60 / TYPICAL_LINE_SECONDS)
    avg = (minutes * 60 / lines) if lines else 0.0
    return (
        f"Not enough {name} to train yet: {minutes:.1f} min of usable recordings ({lines} lines); "
        f"the minimum is {rules.min_minutes:.0f} min. Record about {short:.1f} more minutes: "
        f"roughly {more_lines} more lines of about {TYPICAL_LINE_SECONDS:.0f} s each (a sentence "
        f"of 6-10 words; your lines so far average {avg:.1f} s). Aim for "
        f"{rules.recommended_minutes:.0f} min. Then run this again."
    )


def build(
    cfg: FinetuneConfig,
    speaker: str,
    paths: Paths,
    check_only: bool = False,
    log: Callable[[str], None] = print,
) -> BuildResult:
    lang, rules = cfg.lang, cfg.dataset
    store = Store(paths.studio.recordings)
    try:
        if not store.has_consent(speaker):
            raise DatasetError(
                f"{speaker}: no consent to TTS training in {store.speaker_dir(speaker)}"
                "/consent.json (the studio's consent form, both required boxes)"
            )
        consent = store.consent(speaker) or {}
        if not store.lang_dir(speaker, lang).is_dir():
            raise DatasetError(f"{speaker}: no {lang} recordings in {paths.studio.recordings}")
    except StoreError as exc:
        raise DatasetError(str(exc)) from exc
    script = load_script(paths.studio.scripts, lang, eval_exclusions(paths.studio.evals))
    out_dir = paths.out(speaker, lang)
    previous = {r["id"]: r for r in _read_jsonl(out_dir / "manifest.jsonl")}
    key = processing_key(rules)
    lang_dir = store.lang_dir(speaker, lang)

    kept: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    pending: dict[str, Prepared] = {}
    reused = 0
    for record in _accepted_takes(store, speaker, lang):
        line_id = record["id"]
        line = script.get(line_id)
        text = line.text if line is not None else nfc(str(record.get("text", "")))
        source = lang_dir / str(record.get("file") or f"wav/{line_id}.wav")
        try:
            _check_line(record, line, rules)
            if not source.is_file():
                raise Rejected("missing_file", source.name)
            source_sha = sha256_file(source)
            old = previous.get(line_id)
            target = out_dir / "wavs" / f"{line_id}.wav"
            if (
                old is not None
                and old.get("source_sha256") == source_sha
                and old.get("processing") == key
                and old.get("text") == text
                and target.is_file()
                and sha256_file(target) == old.get("sha256")
            ):
                row = dict(old)
                reused += 1
            else:
                try:
                    rate, samples = read_pcm16(source)
                except (ValueError, EOFError, OSError) as exc:
                    raise Rejected("bad_wav", str(exc)) from exc
                prepared = prepare(samples, rate, text, rules)
                pending[line_id] = prepared
                row = {
                    "id": line_id,
                    "text": text,
                    "file": f"wavs/{line_id}.wav",
                    "sha256": None,  # filled when written
                    "sample_rate": prepared.rate,
                    "seconds": round(prepared.seconds, 3),
                    "speech_s": round(prepared.speech_s, 3),
                    "gain_db": round(prepared.gain_db, 2),
                    "peak_dbfs": round(prepared.peak_dbfs, 2),
                    "speech_dbfs": round(prepared.speech_dbfs, 2),
                    "snr_db": round(prepared.snr_db, 1),
                    "trimmed_lead_s": round(prepared.trimmed_lead_s, 3),
                    "trimmed_tail_s": round(prepared.trimmed_tail_s, 3),
                    "source_file": source.relative_to(lang_dir).as_posix(),
                    "source_sha256": source_sha,
                    "processing": key,
                }
            row.update(
                {
                    "script_file": line.file if line is not None else None,
                    "script_source": line.source if line is not None else None,
                    "studio_warnings": list(record.get("warnings") or []),
                    "recorded_at": record.get("timestamp"),
                }
            )
            kept.append(row)
        except Rejected as rej:
            rejected.append(
                {
                    "id": line_id,
                    "text": text,
                    "reason": rej.code,
                    "detail": rej.detail,
                    "why": REASONS.get(rej.code, rej.code),
                }
            )

    splits = assign_splits((r["id"] for r in kept), rules.split)
    for row in kept:
        row["split"] = splits[row["id"]]
    minutes = sum(float(r["seconds"]) for r in kept) / 60
    ready = minutes >= rules.min_minutes
    message = (
        f"{LANGS[lang]['name']}: {minutes:.1f} min in {len(kept)} lines, ready to train."
        if ready
        else minimum_message(lang, minutes, len(kept), rules)
    )
    card = _card(cfg, speaker, consent, kept, rejected, paths, ready, minutes)
    result = BuildResult(
        out_dir=out_dir,
        ready=ready,
        clips=kept,
        rejected=rejected,
        card=card,
        message=message,
        exit_code=EXIT_OK if ready else EXIT_TOO_LITTLE,
        reused=reused,
    )
    if check_only:
        return result

    out_dir.mkdir(parents=True, exist_ok=True)
    if ready:
        for row in kept:
            prepared_clip = pending.get(row["id"])
            target = out_dir / row["file"]
            if prepared_clip is not None:
                write_pcm16(target, prepared_clip.samples, prepared_clip.rate)
                row["sha256"] = sha256_file(target)
        wanted = {f"{r['id']}.wav" for r in kept}
        for stale in (out_dir / "wavs").glob("*.wav"):
            if stale.name not in wanted:
                stale.unlink()
        _write_jsonl(out_dir / "manifest.jsonl", kept)
        card["manifest_sha256"] = sha256_file(out_dir / "manifest.jsonl")
    else:
        # Never leave an older, bigger dataset behind to be trained on by mistake.
        (out_dir / "manifest.jsonl").unlink(missing_ok=True)
        card["manifest_sha256"] = None
    _write_jsonl(out_dir / "rejected.jsonl", rejected)
    (out_dir / "datacard.json").write_text(
        json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "DATACARD.md").write_text(render_card(card, message), encoding="utf-8")
    result.written = True
    return result


def _split_totals(clips: Sequence[dict[str, Any]]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for name in SPLITS:
        rows = [c for c in clips if c["split"] == name]
        out[name] = {
            "lines": len(rows),
            "minutes": round(sum(float(c["seconds"]) for c in rows) / 60, 2),
        }
    return out


def _card(
    cfg: FinetuneConfig,
    speaker: str,
    consent: dict[str, Any],
    clips: Sequence[dict[str, Any]],
    rejected: Sequence[dict[str, Any]],
    paths: Paths,
    ready: bool,
    minutes: float,
) -> dict[str, Any]:
    rules = cfg.dataset
    agreed = consent.get("agreed") or {}
    warnings: Counter[str] = Counter()
    for c in clips:
        warnings.update(c.get("studio_warnings") or [])
    return {
        "speaker": speaker,
        "lang": cfg.lang,
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "ready": ready,
        "consent": {
            "version": consent.get("version"),
            "date": consent.get("date"),
            **{
                k: agreed.get(k) is True
                for k in (*REQUIRED_CONSENT, "product_voice", "share_recordings")
            },
        },
        "config": cfg.path.name,
        "config_sha256": cfg.sha256,
        "rules": dataclasses.asdict(rules),
        "processing": processing_key(rules),
        "totals": {
            "lines": len(clips),
            "minutes": round(minutes, 2),
            "speech_minutes": round(sum(float(c["speech_s"]) for c in clips) / 60, 2),
        },
        "splits": _split_totals(clips),
        "minimum": {
            "min_minutes": rules.min_minutes,
            "recommended_minutes": rules.recommended_minutes,
            "short_by_minutes": round(max(0.0, rules.min_minutes - minutes), 2),
        },
        "sample_rates": dict(Counter(str(c["sample_rate"]) for c in clips)),
        "rejected": dict(sorted(Counter(r["reason"] for r in rejected).items())),
        "studio_warnings": dict(sorted(warnings.items())),
        "coverage": coverage(clips, paths.content, cfg.lang),
    }


def render_card(card: dict[str, Any], message: str) -> str:
    cov = card["coverage"]
    lines = [
        f"# Data card: {card['speaker']} / {card['lang']}",
        "",
        message,
        "",
        f"Built {card['built_at']} from `{card['config']}` (sha256 {card['config_sha256'][:12]}).",
        "",
        "| Split | Lines | Minutes |",
        "| --- | --- | --- |",
    ]
    for name, t in card["splits"].items():
        lines.append(f"| {name} | {t['lines']} | {t['minutes']:.2f} |")
    lines.append(f"| all | {card['totals']['lines']} | {card['totals']['minutes']:.2f} |")
    c = card["consent"]
    lines += [
        "",
        f"Consent ({c['version']}, {c['date']}): TTS training {c['train_tts']}, "
        f"voice in the product {c['product_voice']}, share recordings {c['share_recordings']}.",
        "",
        "Rejected takes: "
        + (", ".join(f"{k} {v}" for k, v in card["rejected"].items()) or "none")
        + " (details in rejected.jsonl).",
        "",
        "## Course words (verified)",
        "",
        "| Text | Covered |",
        "| --- | --- |",
    ]
    labels = {"own_line": "own line", "in_sentence": "in a sentence", "not_recorded": "no"}
    for w in cov["verified_words"]:
        where = labels[w["status"]] + (f" ({w['split']})" if w["split"] else "")
        lines.append(f"| {w['text']} | {where} |")
    lex = cov["lexicon"]
    lines += [
        "",
        "Whole lexicon (training lines only): "
        + "; ".join(
            f"{trust}: " + ", ".join(f"{k} {v}" for k, v in states.items())
            for trust, states in lex.items()
        )
        + ".",
    ]
    ch, lp = cov["characters"], cov["letter_pairs"]
    lines += [
        "",
        f"Letters in the course but not in the training lines: "
        f"{' '.join(ch['missing']) or 'none'}.",
        f"Letter pairs ({lp['note']}): {lp['covered']} of {lp['course']} covered"
        + (
            f"; most common missing: {' '.join(lp['missing_most_common'][:20])}."
            if lp["missing_most_common"]
            else "."
        ),
        "",
    ]
    return "\n".join(lines)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text("utf-8").splitlines() if x.strip()]


def _write_jsonl(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    tmp.replace(path)


def load_dataset(dataset_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The manifest rows and data card of a built dataset; refuses one that isn't ready."""
    card_path = dataset_dir / "datacard.json"
    if not card_path.exists():
        raise DatasetError(f"no dataset at {dataset_dir}: run tamka_voices.dataset build first")
    card: dict[str, Any] = json.loads(card_path.read_text("utf-8"))
    manifest = dataset_dir / "manifest.jsonl"
    if not card.get("ready") or not manifest.exists():
        raise DatasetError(f"{dataset_dir}: the dataset is below its minimum (see DATACARD.md)")
    if card.get("manifest_sha256") != sha256_file(manifest):
        raise DatasetError(f"{manifest}: changed since the data card was written; rebuild it")
    rows = _read_jsonl(manifest)
    for row in rows:
        path = dataset_dir / row["file"]
        if not path.is_file():
            raise DatasetError(f"{path}: missing (re-sync the dataset)")
    return rows, card


def verify_files(dataset_dir: Path, rows: Sequence[dict[str, Any]]) -> None:
    """Every clip's sha256 against the manifest (after a sync to the GPU machine)."""
    bad = [r["id"] for r in rows if sha256_file(dataset_dir / r["file"]) != r["sha256"]]
    if bad:
        raise DatasetError(f"{len(bad)} clip(s) differ from the manifest: {', '.join(bad[:5])}")


def main(argv: list[str] | None = None, paths: Paths | None = None) -> int:
    paths = paths or Paths()
    ap = argparse.ArgumentParser(
        prog="python -m tamka_voices.dataset",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("build", help="check, clean and split the accepted takes")
    p.add_argument("--speaker", required=True)
    p.add_argument("--lang", required=True, choices=list(LANGS))
    p.add_argument("--config", type=Path, help="default: configs/finetune.<lang>.yaml")
    p.add_argument("--check", action="store_true", help="report only; write nothing")
    args = ap.parse_args(argv)
    try:
        cfg = load_config(args.config or default_config_path(args.lang))
        if cfg.lang != args.lang:
            raise ConfigError(f"{cfg.path.name} is for {cfg.lang}, not {args.lang}")
        cfg = cfg.with_speaker(args.speaker)
        result = build(cfg, cfg.speaker_id, paths, check_only=args.check)
    except (ConfigError, DatasetError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    card = result.card
    print(render_card(card, result.message))
    if result.rejected:
        print("Left out:")
        for r in result.rejected:
            detail = f" ({r['detail']})" if r["detail"] else ""
            print(f"  {r['id']}: {r['why']}{detail}")
    if result.written:
        print(f"Wrote {result.out_dir} ({result.reused} clips unchanged since the last build).")
    if not result.ready:
        print(result.message, file=sys.stderr)
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
