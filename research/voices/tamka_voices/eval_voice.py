"""The listening test for an own voice: synthetic clips next to the owner's real takes, blind.

    uv run --extra gpu python -m tamka_voices.eval_voice --config configs/finetune.sw.yaml \\
        --speaker <id>                       # render the clips + write the sheet and the page (GPU)
    uv run python -m tamka_voices.eval_voice --config ... --speaker <id> --page-only   # anywhere
    uv run python -m tamka_voices.eval_voice --config ... --speaker <id> \\
        --score listen-notes.csv --ab ab-notes.csv            # count the owner's answers

What is rendered (into out/finetune/<run_name>/listen/):
- every **held-out test line** of the dataset (never trained on), each with the owner's real take;
- every **verified course word and phrase** (content/, `trust: verified`, signed), with the owner's
  take when there is one, marked "in training" when that take was trained on.

Systems (`listen.systems` in the config): `finetuned` (the export of `finetune`), `ref-prompt`
(stock Sauti TTS prompted with a 5-10 s clip of the owner's own training lines: the speaker
adaptation the model supports without training, as a baseline to beat) and `stock` (Sauti's own
voice). Every clip, synthetic or real, is trimmed and levelled like the dataset and written at one
sample rate, so in the A/B only the voice differs.

Outputs:
- `listen-sheet.csv`: the owner's listen-notes.csv format (clip_id, language, model, voice, text,
  seconds, cer, sounds_right, notes), answers blank;
- `listen.html`: a self-contained page (no external requests). Pairs "A / B" (one real take, one
  synthetic, in a seeded random order): "Which one is your real recording?" and "Sounds right?"
  for each; then texts with no real take. Hints stay hidden until "Show answers and hints".
  "Save notes" downloads listen-notes.csv; "Save A/B" downloads ab-notes.csv;
- `eval.jsonl` (one row per clip) and `summary.json` (hints per system);
- with `--bundle` (R-13): `listening-bundle.zip`, the same pairs for other listeners on Tamka's
  `/admin/listening` (rendered clips only, never a model; `tamka_voices.listening_bundle`).

The numbers are **hints only**: Whisper CER (Kiswahili; Nandi gets a transcript and "not reliable",
never a number) and the duration ratio against the real take. Speaker similarity is not measured:
no approved speaker-embedding model (ask before adding one). The owner's ears decide (docs/12).
"""

from __future__ import annotations

import argparse
import array
import base64
import csv
import html
import io
import json
import random
import statistics
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from tamka_voices import DEFAULT_CONTENT, DEFAULT_LOCK, DEFAULT_OUT
from tamka_voices.audio import read_pcm16, write_pcm16
from tamka_voices.build_listen import CSP, LANG_NAMES, STYLE
from tamka_voices.cer import cer
from tamka_voices.check_asr import LANGUAGE_TOKEN, NANDI_NOTE, SCORED_LANGS
from tamka_voices.content import verified_targets
from tamka_voices.dataset import DatasetError, clean_for_listening, load_dataset
from tamka_voices.finetune import dataset_dir_for, run_dir_for
from tamka_voices.ftconfig import ConfigError, FinetuneConfig, load_config
from tamka_voices.listening_bundle import write_bundle
from tamka_voices.lock import Lock, LockError, load_lock
from tamka_voices.studio.qc import letters_in
from tamka_voices.synth_stock import clip_seed, read_jsonl, write_jsonl

SHEET_HEADER = (
    "clip_id",
    "language",
    "model",
    "voice",
    "text",
    "seconds",
    "cer",
    "sounds_right",
    "notes",
)
AB_HEADER = (
    "pair_id",
    "text",
    "language",
    "system",
    "clip_a",
    "clip_b",
    "real",
    "picked",
    "correct",
)
REAL = "real"
NOT_MEASURED = (
    "no approved speaker-embedding model in models.lock (ask the owner before adding one)"
)


class Synth(Protocol):
    def synthesize(
        self, text: str, voice: str, seed: int
    ) -> tuple[Sequence[float], int, dict[str, Any]]: ...


class Asr(Protocol):
    def transcribe(self, wav: Path, language: str) -> str: ...


Resampler = Callable[[array.array[int], int, int], array.array[int]]
SynthFactory = Callable[[str, Path | None], Synth]  # (system, reference manifest) → backend


@dataclass
class Target:
    id: str
    text: str
    sets: list[str] = field(default_factory=list)  # held_out, course
    real: dict[str, Any] | None = None  # the dataset row of the owner's take
    sources: list[str] = field(default_factory=list)

    @property
    def in_training(self) -> bool:
        return self.real is not None and self.real["split"] in ("train", "val")


def eval_targets(rows: Sequence[dict[str, Any]], content_dir: Path, lang: str) -> list[Target]:
    """Held-out test lines, then verified course texts (merged when they are the same text)."""
    out: dict[str, Target] = {}
    by_text = {r["text"]: r for r in rows}
    for r in sorted((r for r in rows if r["split"] == "test"), key=lambda r: r["id"]):
        out[r["text"]] = Target(id=r["id"], text=r["text"], sets=["held_out"], real=r)
    for t in verified_targets(content_dir, [lang]):
        if t.text in out:
            out[t.text].sets.append("course")
            out[t.text].sources = list(t.sources)
            continue
        row = by_text.get(t.text)
        out[t.text] = Target(
            id=row["id"] if row else t.id,
            text=t.text,
            sets=["course"],
            real=row,
            sources=list(t.sources),
        )
    return list(out.values())


def model_and_voice(system: str, cfg: FinetuneConfig) -> tuple[str, str]:
    return {
        "finetuned": (cfg.run_name, cfg.speaker_id),
        "ref-prompt": (cfg.base_model.name, f"ref:{cfg.speaker_id}"),
        "stock": (cfg.base_model.name, "default"),
        REAL: ("owner-recording", cfg.speaker_id),
    }[system]


def choose_reference(
    rows: Sequence[dict[str, Any]], seconds: tuple[float, float]
) -> list[dict[str, Any]]:
    """Training clips (longest first, at the most common rate) that add up to the range."""
    train = [r for r in rows if r["split"] == "train"]
    if not train:
        return []
    rate = Counter(r["sample_rate"] for r in train).most_common(1)[0][0]
    low, high = seconds
    chosen: list[dict[str, Any]] = []
    total = 0.0
    for r in sorted(
        (r for r in train if r["sample_rate"] == rate),
        key=lambda r: (-float(r["seconds"]), r["id"]),
    ):
        if total >= low:
            break
        if total + float(r["seconds"]) <= high:
            chosen.append(r)
            total += float(r["seconds"]) + 0.3
    return chosen if total >= min(2.0, low) else []


def write_reference(
    dataset_dir: Path, clips: Sequence[dict[str, Any]], out_dir: Path, lang: str
) -> Path:
    """ref.wav (the clips joined by 0.3 s of silence) and ref.json, dia-infer's manifest format."""
    joined = array.array("h")
    rate = int(clips[0]["sample_rate"])
    for n, row in enumerate(clips):
        r, samples = read_pcm16(dataset_dir / row["file"])
        if r != rate:
            raise DatasetError("reference clips must share one sample rate")
        if n:
            joined.extend(array.array("h", bytes(2 * int(0.3 * rate))))
        joined.extend(samples)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_pcm16(out_dir / "ref.wav", joined, rate)
    manifest = {
        "id": "owner",
        "language": lang,
        "audio": "ref.wav",
        "transcript": " ".join(r["text"] for r in clips),
        "lines": [r["id"] for r in clips],
    }
    path = out_dir / "ref.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", "utf-8")
    return path


def to_pcm16(samples: Sequence[float]) -> array.array[int]:
    return array.array("h", (round(max(-1.0, min(1.0, float(s))) * 32767) for s in samples))


def speaker_rate(rows: Sequence[dict[str, Any]]) -> float | None:
    """Median letters per second of speech over the owner's training clips."""
    rates = [
        letters_in(r["text"]) / float(r["speech_s"])
        for r in rows
        if r["split"] == "train" and float(r.get("speech_s") or 0) > 0
    ]
    return statistics.median(rates) if rates else None


def render(
    cfg: FinetuneConfig,
    rows: Sequence[dict[str, Any]],
    dataset_dir: Path,
    content_dir: Path,
    listen_dir: Path,
    make_synth: SynthFactory,
    resample: Resampler,
    asr: Asr | None,
    asr_name: str | None,
    force: bool = False,
    log: Callable[[str], None] = print,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Render every (target, system, seed) clip and the real takes; returns the eval rows.
    `limit` keeps the first N texts (the pipeline's smoke run)."""
    rate = cfg.listen.sample_rate
    rules = cfg.dataset
    targets = eval_targets(rows, content_dir, cfg.lang)[:limit]
    existing = {r["clip_id"]: r for r in read_jsonl(listen_dir / "eval.jsonl")}
    out: dict[str, dict[str, Any]] = {}
    lps = speaker_rate(rows)

    def base_row(target: Target, system: str, clip_id: str) -> dict[str, Any]:
        model, voice = model_and_voice(system, cfg)
        return {
            "clip_id": clip_id,
            "target_id": target.id,
            "text": target.text,
            "language": cfg.lang,
            "system": system,
            "model": model,
            "voice": voice,
            "sets": target.sets,
            "in_training": target.in_training,
            "sources": target.sources,
        }

    for target in targets:
        if target.real is None:
            continue
        clip_id = f"{target.id}.{REAL}"
        rel = Path("clips") / REAL / f"{target.id}.wav"
        if not force and clip_id in existing and (listen_dir / rel).exists():
            out[clip_id] = existing[clip_id]
            continue
        src_rate, samples = read_pcm16(dataset_dir / target.real["file"])
        resampled = resample(samples, src_rate, rate) if src_rate != rate else samples
        cleaned, speech_s = clean_for_listening(resampled, rate, target.text, rules)
        seconds = write_pcm16(listen_dir / rel, cleaned, rate)
        out[clip_id] = {
            **base_row(target, REAL, clip_id),
            "file": rel.as_posix(),
            "seconds": round(seconds, 3),
            "speech_s": round(speech_s, 3),
            "seed": None,
            "split": target.real["split"],
        }

    reference: Path | None = None
    if "ref-prompt" in cfg.listen.systems:
        clips = choose_reference(rows, cfg.listen.reference_seconds)
        if not clips:
            raise DatasetError("ref-prompt: no training clips to build a reference from")
        reference = write_reference(dataset_dir, clips, listen_dir / "reference", cfg.lang)
    for system in cfg.listen.systems:
        backend: Synth | None = None
        for target in targets:
            for n in range(cfg.listen.seeds):
                clip_id = f"{target.id}.{system}.s{n + 1}"
                rel = Path("clips") / system / f"{target.id}.s{n + 1}.wav"
                if not force and clip_id in existing and (listen_dir / rel).exists():
                    out[clip_id] = existing[clip_id]
                    continue
                if backend is None:
                    backend = make_synth(system, reference if system == "ref-prompt" else None)
                seed = clip_seed(clip_id)
                audio, got_rate, params = backend.synthesize(target.text, "default", seed)
                pcm = to_pcm16(audio)
                if got_rate != rate:
                    pcm = resample(pcm, got_rate, rate)
                cleaned, speech_s = clean_for_listening(pcm, rate, target.text, rules)
                seconds = write_pcm16(listen_dir / rel, cleaned, rate)
                real = out.get(f"{target.id}.{REAL}")
                ratio = (speech_s / float(real["speech_s"])) if real and real["speech_s"] else None
                expected = (letters_in(target.text) / lps) if lps else None
                out[clip_id] = {
                    **base_row(target, system, clip_id),
                    "file": rel.as_posix(),
                    "seconds": round(seconds, 3),
                    "speech_s": round(speech_s, 3),
                    "seed": seed,
                    "params": params,
                    "duration_ratio": round(ratio, 3) if ratio is not None else None,
                    "duration_ratio_expected": round(speech_s / expected, 3) if expected else None,
                    "speaker_similarity": None,
                }
                write_jsonl(listen_dir / "eval.jsonl", list(out.values()))
                log(f"{clip_id}: {target.text!r} ({seconds:.2f} s)")
        backend = None  # free the model before the next system

    if asr is not None and asr_name is not None:
        token = LANGUAGE_TOKEN.get(cfg.lang, "swahili")
        scored = cfg.lang in SCORED_LANGS
        for row in out.values():
            old = row.get("asr")
            if old and not force:
                continue
            heard = asr.transcribe(listen_dir / row["file"], token)
            row["asr"] = {
                "checker": asr_name,
                "transcript": heard,
                "cer": round(cer(row["text"], heard), 4) if scored else None,
                "note": "hint only" if scored else f"hint only; {NANDI_NOTE}",
            }
    rows_out = sorted(out.values(), key=lambda r: (r["target_id"], r["system"], r["clip_id"]))
    write_jsonl(listen_dir / "eval.jsonl", rows_out)
    return rows_out


def _cer_text(row: dict[str, Any]) -> str:
    value = (row.get("asr") or {}).get("cer")
    return f"{float(value):.4f}" if value is not None else ""


def write_sheet(rows: Sequence[dict[str, Any]], path: Path) -> None:
    """listen-sheet.csv: the owner's listen-notes.csv columns, answers blank."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(SHEET_HEADER)
    for r in rows:
        writer.writerow(
            [
                r["clip_id"],
                r["language"],
                r["model"],
                r["voice"],
                r["text"],
                f"{float(r['seconds']):.3f}",
                _cer_text(r),
                "",
                "",
            ]
        )
    path.write_text(buf.getvalue(), encoding="utf-8")


def make_pairs(rows: Sequence[dict[str, Any]], seed: int) -> list[dict[str, Any]]:
    """One blind pair per synthetic clip that has a real take: A/B order from a seeded RNG."""
    real = {r["target_id"]: r for r in rows if r["system"] == REAL}
    pairs: list[dict[str, Any]] = []
    for r in rows:
        if r["system"] == REAL or r["target_id"] not in real:
            continue
        pair_id = f"{r['clip_id']}~real"
        flip = random.Random(f"{seed}:{pair_id}").random() < 0.5
        a, b = (real[r["target_id"]], r) if flip else (r, real[r["target_id"]])
        pairs.append(
            {
                "pair_id": pair_id,
                "text": r["text"],
                "language": r["language"],
                "system": r["system"],
                "a": a["clip_id"],
                "b": b["clip_id"],
                "real": "A" if flip else "B",
            }
        )
    return pairs


def summarise(rows: Sequence[dict[str, Any]], cfg: FinetuneConfig) -> dict[str, Any]:
    by_system: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_system[r["system"]].append(r)
    out: dict[str, Any] = {
        "run_name": cfg.run_name,
        "lang": cfg.lang,
        "speaker": cfg.speaker,
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "note": "hints only: the owner's listening decides",
        "systems": {},
    }
    for system, items in sorted(by_system.items()):
        cers = [
            float(r["asr"]["cer"]) for r in items if (r.get("asr") or {}).get("cer") is not None
        ]
        ratios = [float(r["duration_ratio"]) for r in items if r.get("duration_ratio")]
        out["systems"][system] = {
            "clips": len(items),
            "held_out": sum(1 for r in items if "held_out" in r["sets"]),
            "course": sum(1 for r in items if "course" in r["sets"]),
            "cer_hint_median": round(statistics.median(cers), 4) if cers else None,
            "duration_ratio_median": round(statistics.median(ratios), 3) if ratios else None,
            "speaker_similarity": None if system != REAL else "n/a",
        }
    out["speaker_similarity"] = NOT_MEASURED
    return out


PAGE_SCRIPT = """
(function () {
  const data = JSON.parse(document.getElementById("eval-data").textContent);
  const KEY = "tamka-own-voice:" + data.run + ":";
  function store(k, v) { try { localStorage.setItem(KEY + k, v); } catch (e) {} }
  function restore(k) { try { return localStorage.getItem(KEY + k); } catch (e) { return null; } }
  const fields = Array.from(document.querySelectorAll("[data-field]"));
  function same(k) { return document.querySelectorAll('[data-field="' + k + '"]'); }
  fields.forEach(function (el) {
    const k = el.dataset.field; const v = restore(k); if (v !== null) el.value = v;
    el.addEventListener(el.tagName === "SELECT" ? "change" : "input", function () {
      store(k, el.value);
      same(k).forEach(function (o) { if (o !== el) o.value = el.value; });
    });
  });
  function value(k) {
    let v = ""; same(k).forEach(function (el) { if (el.value) v = el.value; }); return v;
  }
  function cell(v) {
    v = v == null ? "" : String(v);
    return /[",\\n\\r]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
  }
  function download(name, lines) {
    const blob = new Blob(["\\ufeff" + lines.join("\\r\\n") + "\\r\\n"], {type: "text/csv"});
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    document.getElementById("status").textContent = "Saved " + name + " (" +
      (lines.length - 1) + " rows).";
  }
  document.getElementById("save-notes").addEventListener("click", function () {
    const lines = [data.sheet_header.join(",")];
    data.clips.forEach(function (c) {
      lines.push([c.clip_id, c.language, c.model, c.voice, c.text, c.seconds, c.cer,
                  value(c.key + ":ok"), value(c.key + ":note")].map(cell).join(","));
    });
    download("listen-notes.csv", lines);
  });
  document.getElementById("save-ab").addEventListener("click", function () {
    const lines = [data.ab_header.join(",")];
    data.pairs.forEach(function (p) {
      const picked = value(p.key + ":real");
      const correct = picked === "" ? "" : (picked === p.real ? "yes" : "no");
      lines.push([p.pair_id, p.text, p.language, p.system, p.a, p.b, p.real, picked,
                  correct].map(cell).join(","));
    });
    download("ab-notes.csv", lines);
  });
  document.getElementById("reveal").addEventListener("click", function () {
    if (!window.confirm("Show which clip is real and the hints? Answer every pair first.")) {
      return;
    }
    document.querySelectorAll("[data-answer]").forEach(function (el) {
      el.hidden = false;
    });
    document.getElementById("hints").hidden = false;
    document.getElementById("status").textContent = "Answers and hints shown.";
  });
})();
"""


def _audio(listen_dir: Path, row: dict[str, Any], label: str) -> str:
    wav = (listen_dir / row["file"]).read_bytes()
    src = "data:audio/wav;base64," + base64.b64encode(wav).decode("ascii")
    return f'<audio controls preload="none" src="{src}" aria-label="{html.escape(label)}"></audio>'


def _select(field_key: str, label: str, options: Sequence[tuple[str, str]], uid: str) -> str:
    opts = "".join(
        f'<option value="{html.escape(v)}">{html.escape(t)}</option>' for v, t in options
    )
    return (
        f'<label class="check" for="{uid}">{html.escape(label)}</label> '
        f'<select id="{uid}" data-field="{html.escape(field_key)}">{opts}</select>'
    )


OK_OPTIONS = (("", ""), ("yes", "Yes"), ("no", "No"), ("unsure", "Not sure"))


def build_page(
    rows: Sequence[dict[str, Any]], listen_dir: Path, cfg: FinetuneConfig, credits: Sequence[str]
) -> str:
    esc = html.escape
    keys = {r["clip_id"]: f"k{n}" for n, r in enumerate(rows, 1)}
    by_id = {r["clip_id"]: r for r in rows}
    pairs = make_pairs(rows, cfg.train.seed)
    for n, p in enumerate(pairs, 1):
        p["key"] = f"p{n}"
    lang_attr = esc(cfg.lang.split("-")[0])
    pair_html: list[str] = []
    for p in pairs:
        a, b = by_id[p["a"]], by_id[p["b"]]
        uid = p["key"]
        synthetic = b if p["real"] == "A" else a
        answer = f"Real: {p['real']}. Synthetic: {esc(synthetic['model'])}"
        pair_html.append(
            f'<tr><td class="text" lang="{lang_attr}">{esc(p["text"])}</td>'
            f"<td>A {_audio(listen_dir, a, 'Clip A: ' + p['text'])}<br>"
            + _select(keys[a["clip_id"]] + ":ok", "A sounds right?", OK_OPTIONS, f"{uid}-aok")
            + f"</td><td>B {_audio(listen_dir, b, 'Clip B: ' + p['text'])}<br>"
            + _select(keys[b["clip_id"]] + ":ok", "B sounds right?", OK_OPTIONS, f"{uid}-bok")
            + "</td><td>"
            + _select(
                uid + ":real",
                "Which is your real recording?",
                (("", ""), ("A", "A"), ("B", "B"), ("unsure", "Can't tell")),
                f"{uid}-real",
            )
            + f'<p class="muted" data-answer hidden>{answer}</p></td>'
            f'<td><label class="sr-only" for="{uid}-note">Notes</label>'
            f'<input type="text" id="{uid}-note" autocomplete="off" '
            f'data-field="{keys[synthetic["clip_id"]]}:note"></td></tr>'
        )
    singles: list[str] = []
    paired = {p["a"] for p in pairs} | {p["b"] for p in pairs}
    by_target: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r["clip_id"] not in paired and r["system"] != REAL:
            by_target[r["target_id"]].append(r)
    for target_id, items in by_target.items():
        random.Random(f"{cfg.train.seed}:{target_id}").shuffle(items)
        for n, r in enumerate(items, 1):
            k = keys[r["clip_id"]]
            singles.append(
                f'<tr><td class="text" lang="{lang_attr}">{esc(r["text"])}</td>'
                f"<td>{n} {_audio(listen_dir, r, f'Clip {n}: ' + r['text'])}"
                f'<p class="muted" data-answer hidden>{esc(r["model"])} · {esc(r["voice"])}</p>'
                f"</td><td>{_select(k + ':ok', 'Sounds right?', OK_OPTIONS, k + '-ok')}</td>"
                f'<td><label class="sr-only" for="{k}-note">Notes</label>'
                f'<input type="text" id="{k}-note" autocomplete="off" data-field="{k}:note"></td>'
                "</tr>"
            )
    hints: list[str] = []
    for r in rows:
        asr = r.get("asr") or {}
        if asr.get("cer") is not None:
            pct = f"{100 * float(asr['cer']):.1f}%"
            heard = f"{pct} CER (hint only), heard “{esc(asr['transcript'])}”"
        elif asr:
            heard = f"heard “{esc(asr.get('transcript') or '')}” ({esc(asr.get('note', ''))})"
        else:
            heard = "not checked"
        ratio = r.get("duration_ratio")
        hints.append(
            f"<tr><td>{esc(r['text'])}</td><td>{esc(r['model'])} · {esc(r['voice'])}</td>"
            f"<td>{heard}</td><td>{'' if ratio is None else f'{float(ratio):.2f}'}</td>"
            f"<td>{'yes' if r['in_training'] else 'no'}</td></tr>"
        )
    clips_data = [
        {
            "key": keys[r["clip_id"]],
            "clip_id": r["clip_id"],
            "language": r["language"],
            "model": r["model"],
            "voice": r["voice"],
            "text": r["text"],
            "seconds": f"{float(r['seconds']):.3f}",
            "cer": _cer_text(r),
        }
        for r in rows
    ]
    data = {
        "run": cfg.run_name,
        "sheet_header": list(SHEET_HEADER),
        "ab_header": list(AB_HEADER),
        "clips": clips_data,
        "pairs": [
            {k: p[k] for k in ("key", "pair_id", "text", "language", "system", "a", "b", "real")}
            for p in pairs
        ],
    }
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    lang_name = LANG_NAMES.get(cfg.lang, cfg.lang)
    credit_html = "".join(f"<li>{esc(c)}</li>" for c in credits)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<title>Tamka own voice: {esc(cfg.run_name)}</title>
<style>{STYLE}</style>
</head>
<body>
<main>
<h1>Own voice, {esc(lang_name)}: blind listening test</h1>
<p>Research only: nothing here reaches learners. Each pair below has one of your real recordings
and one synthetic clip, in a random order. Pick the real one, and say for each clip whether it
sounds right. Use headphones. Don't open the page source: it holds the answers. Your answers stay
in this browser until you save them.</p>
<p><button type="button" id="save-notes">Save notes (CSV)</button>
<button type="button" id="save-ab">Save A/B (CSV)</button>
<button type="button" id="reveal">Show answers and hints</button>
<span id="status" role="status" aria-live="polite"></span></p>
<h2>Pairs: which one is you? ({len(pairs)})</h2>
<table>
<thead><tr><th scope="col">Text</th><th scope="col">A</th><th scope="col">B</th>
<th scope="col">Real one</th><th scope="col">Notes on the synthetic one</th></tr></thead>
<tbody>{"".join(pair_html)}</tbody>
</table>
<h2>No real recording to compare ({len(singles)})</h2>
<table>
<thead><tr><th scope="col">Text</th><th scope="col">Listen</th>
<th scope="col">Sounds right?</th><th scope="col">Notes</th></tr></thead>
<tbody>{"".join(singles)}</tbody>
</table>
<section id="hints" hidden>
<h2>Hints (not a quality score)</h2>
<p>Whisper's character error rate says whether the words were there, not whether they sound like a
Kenyan speaker; the duration ratio compares the speech length with your real take. Speaker
similarity: not measured ({esc(NOT_MEASURED)}).</p>
<table>
<thead><tr><th scope="col">Text</th><th scope="col">Model · voice</th><th scope="col">ASR</th>
<th scope="col">Duration ratio</th><th scope="col">Text in training</th></tr></thead>
<tbody>{"".join(hints)}</tbody>
</table>
</section>
<h2>Credits</h2>
<ul>{credit_html}</ul>
</main>
<script type="application/json" id="eval-data">{payload}</script>
<script>{PAGE_SCRIPT}</script>
</body>
</html>
"""


def credits_for(lock: Lock, cfg: FinetuneConfig, asr_name: str | None) -> list[str]:
    names = {cfg.base_model.name} | ({asr_name} if asr_name else set())
    out = [
        str(m["attribution"])
        for m in lock.raw["models"]
        if m["name"] in names and m.get("attribution")
    ]
    out += [
        str(c["attribution"])
        for c in lock.raw.get("components", [])
        if c["name"] == cfg.base_model.codec
    ]
    return out


def score(notes_path: Path, ab_path: Path | None, rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """The owner's answers per system: 'sounds right' rate and how often the A/B fooled them."""
    by_clip = {r["clip_id"]: r for r in rows}
    with notes_path.open(encoding="utf-8-sig", newline="") as f:
        notes = list(csv.DictReader(f))
    if notes and tuple(notes[0].keys()) != SHEET_HEADER:
        raise ValueError(f"{notes_path.name}: columns must be {','.join(SHEET_HEADER)}")
    result: dict[str, Any] = {"systems": {}}
    groups: dict[str, Counter[str]] = defaultdict(Counter)
    for n in notes:
        row = by_clip.get(n["clip_id"])
        system = row["system"] if row else n["model"]
        groups[system][n["sounds_right"] or "unanswered"] += 1
    for system, counts in sorted(groups.items()):
        answered = counts["yes"] + counts["no"] + counts["unsure"]
        result["systems"][system] = {
            **dict(counts),
            "sounds_right_rate": round(counts["yes"] / answered, 3) if answered else None,
            "n": answered,
        }
    if ab_path is not None:
        with ab_path.open(encoding="utf-8-sig", newline="") as f:
            ab = list(csv.DictReader(f))
        per: dict[str, Counter[str]] = defaultdict(Counter)
        for p in ab:
            if not p["picked"]:
                continue
            outcome = "spotted" if p["correct"] == "yes" else "fooled"
            per[p["system"]][outcome] += 1
        result["ab"] = {
            s: {
                **dict(c),
                "n": sum(c.values()),
                "fooled_rate": round(c["fooled"] / sum(c.values()), 3),
            }
            for s, c in sorted(per.items())
        }
    return result


def torch_resample(samples: array.array[int], rate: int, target: int) -> array.array[int]:
    """GPU machine: torchaudio's resampler (the same one SautiTtsBackend uses)."""
    import torch
    import torchaudio

    audio = torch.tensor(list(samples), dtype=torch.float32) / 32768.0
    out = torchaudio.functional.resample(audio, rate, target)
    return to_pcm16(out.tolist())


def main(
    argv: list[str] | None = None,
    out: Path = DEFAULT_OUT,
    content_dir: Path = DEFAULT_CONTENT,
    make_synth: SynthFactory | None = None,
    asr: Asr | None = None,
    resample: Resampler = torch_resample,
) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--speaker")
    ap.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    ap.add_argument("--page-only", action="store_true", help="rebuild the sheet and page only")
    ap.add_argument("--force", action="store_true", help="re-render clips that exist")
    ap.add_argument("--no-asr", action="store_true", help="skip the Whisper hint")
    ap.add_argument("--score", type=Path, help="a saved listen-notes.csv to count")
    ap.add_argument("--ab", type=Path, help="with --score: the saved ab-notes.csv")
    ap.add_argument("--limit", type=int, help="render only the first N texts (smoke test)")
    ap.add_argument(
        "--bundle",
        action="store_true",
        help="also write listen/listening-bundle.zip for /admin/listening (clips only, R-13)",
    )
    ap.add_argument("--title", help="with --bundle: the test's title, as listeners see it")
    args = ap.parse_args(argv)
    try:
        cfg = load_config(args.config).with_speaker(args.speaker)
        lock = load_lock(args.lock)
        listen_dir = run_dir_for(cfg, out) / "listen"
        asr_name = None if args.no_asr else cfg.listen.asr_hint
        if args.score:
            result = score(args.score, args.ab, read_jsonl(listen_dir / "eval.jsonl"))
            (listen_dir / "results.json").write_text(json.dumps(result, indent=2) + "\n", "utf-8")
            print(json.dumps(result, indent=2))
            return 0
        rows = run_listening(
            cfg,
            lock,
            out,
            content_dir,
            page_only=args.page_only,
            force=args.force,
            limit=args.limit,
            asr_name=asr_name,
            make_synth=make_synth,
            asr=asr,
            resample=resample,
        )
        bundle = None
        if args.bundle:
            bundle = write_bundle(
                rows,
                make_pairs(rows, cfg.train.seed),
                listen_dir,
                lang=cfg.lang,
                title=args.title or f"{LANG_NAMES.get(cfg.lang, cfg.lang)} voice listening test",
                seed=cfg.train.seed,
            )
    except (ConfigError, LockError, DatasetError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {listen_dir / 'listen.html'} ({len(rows)} clips) and listen-sheet.csv")
    if bundle is not None:
        print(f"wrote {bundle}: upload it on /admin/listening (rendered clips only, no model)")
    return 0


def run_listening(
    cfg: FinetuneConfig,
    lock: Lock,
    out: Path = DEFAULT_OUT,
    content_dir: Path = DEFAULT_CONTENT,
    page_only: bool = False,
    force: bool = False,
    limit: int | None = None,
    asr_name: str | None = None,
    make_synth: SynthFactory | None = None,
    asr: Asr | None = None,
    resample: Resampler = torch_resample,
) -> list[dict[str, Any]]:
    """Render (unless `page_only`), then write listen-sheet.csv, listen.html and summary.json."""
    run_dir = run_dir_for(cfg, out)
    listen_dir = run_dir / "listen"
    dataset_dir = dataset_dir_for(cfg, out)
    if page_only:
        rows = read_jsonl(listen_dir / "eval.jsonl")
        if not rows:
            raise DatasetError(f"no clips in {listen_dir / 'eval.jsonl'}: render them first")
    else:
        data_rows, _card = load_dataset(dataset_dir)
        synth = make_synth or gpu_synth_factory(cfg, lock, out, run_dir)
        checker = asr
        if checker is None and asr_name is not None:
            from tamka_voices.backends import make_asr

            pin = lock.model(asr_name)
            checker = make_asr(lock, pin, out / "models" / pin.name)
        rows = render(
            cfg,
            data_rows,
            dataset_dir,
            content_dir,
            listen_dir,
            synth,
            resample,
            checker,
            asr_name,
            force=force,
            limit=limit,
        )
    write_sheet(rows, listen_dir / "listen-sheet.csv")
    page = build_page(rows, listen_dir, cfg, credits_for(lock, cfg, asr_name))
    (listen_dir / "listen.html").write_text(page, encoding="utf-8")
    (listen_dir / "summary.json").write_text(
        json.dumps(summarise(rows, cfg), ensure_ascii=False, indent=2) + "\n", "utf-8"
    )
    return rows


def gpu_synth_factory(cfg: FinetuneConfig, lock: Lock, out: Path, run_dir: Path) -> SynthFactory:
    """The real backends: the exported fine-tune, or stock Sauti TTS (with the owner's reference
    clip for ref-prompt). Never dia-infer's bundled reference voice."""
    from tamka_voices.backends import SautiTtsBackend

    lock.component(cfg.base_model.codec)
    stock_dir = out / "models" / cfg.base_model.name

    def factory(system: str, reference: Path | None) -> Synth:
        if system == "finetuned":
            export = run_dir / "export"
            if not (export / "model.pth").exists():
                raise DatasetError(f"no exported model in {export}: run finetune first")
            return SautiTtsBackend(export, reference_manifest=None, rate=cfg.listen.sample_rate)
        if system == "ref-prompt":
            return SautiTtsBackend(
                stock_dir, reference_manifest=reference, rate=cfg.listen.sample_rate
            )
        return SautiTtsBackend(stock_dir, reference_manifest=None, rate=cfg.listen.sample_rate)

    return factory


if __name__ == "__main__":
    sys.exit(main())
