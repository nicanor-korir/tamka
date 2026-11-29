"""`studio report`: per-language totals, the numbers to check before any training run.

R-13 (owner decision 8): minutes of **speech** per speaker and language toward the 20-minute
first goal and the 60-minute target, next to the raw minutes. Speech = each accepted take with
the silence before and after the speech trimmed (the take check's `leading_silence_s` and
`trailing_silence_s`, the same frame VAD the dataset trims with); raw = the takes as recorded.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from tamka_voices.studio import LANGS, StudioPaths
from tamka_voices.studio.scripts import apply_edits, eval_exclusions, load_script
from tamka_voices.studio.store import Store

GOALS_MINUTES = (20, 60)  # owner decision 8: 20 minutes first, 60 minutes each
BAR_WIDTH = 30


def speech_seconds(take: dict[str, Any]) -> float:
    """An accepted take's speech: its duration without the leading and trailing silence."""
    duration = float(take.get("duration_s") or 0.0)
    qc = take.get("qc") or {}
    lead = float(qc.get("leading_silence_s") or 0.0)
    tail = float(qc.get("trailing_silence_s") or 0.0)
    if "no_speech" in (take.get("warnings") or []):
        return 0.0
    return max(0.0, duration - lead - tail)


def bar(minutes: float, goal: float, width: int = BAR_WIDTH) -> str:
    """`[#######.......]  7.0 / 20 min (35%)`"""
    frac = min(1.0, minutes / goal) if goal else 0.0
    filled = round(frac * width)
    return f"[{'#' * filled}{'.' * (width - filled)}] {minutes:5.1f} / {goal:g} min ({frac:.0%})"


@dataclass
class LangTotals:
    lang: str
    speaker: str
    script_lines: int = 0  # recordable lines (eval-set lines excluded)
    excluded_lines: int = 0
    accepted_lines: int = 0
    skipped_lines: int = 0
    accepted_seconds: float = 0.0
    speech_seconds: float = 0.0  # accepted takes, leading and trailing silence trimmed
    corpus_lines: int = 0  # accepted lines from a corpus script (R-13)
    edited_lines: int = 0  # ... whose text the speaker edited
    takes: int = 0
    sample_rates: set[int] = field(default_factory=set)
    warnings: Counter[str] = field(default_factory=Counter)  # over accepted takes
    lines_with_warnings: int = 0
    changed_text: int = 0  # accepted takes whose script line now reads differently

    @property
    def minutes(self) -> float:
        return self.accepted_seconds / 60

    @property
    def speech_minutes(self) -> float:
        return self.speech_seconds / 60

    def to_json(self) -> dict[str, Any]:
        return {
            "lang": self.lang,
            "speaker": self.speaker,
            "script_lines": self.script_lines,
            "excluded_lines": self.excluded_lines,
            "accepted_lines": self.accepted_lines,
            "skipped_lines": self.skipped_lines,
            "accepted_minutes": round(self.minutes, 2),
            "speech_minutes": round(self.speech_minutes, 2),
            "goals_minutes": list(GOALS_MINUTES),
            "goal_progress": {
                str(g): round(min(1.0, self.speech_minutes / g), 3) for g in GOALS_MINUTES
            },
            "corpus_lines": self.corpus_lines,
            "edited_lines": self.edited_lines,
            "takes": self.takes,
            "sample_rates": sorted(self.sample_rates),
            "warnings": dict(sorted(self.warnings.items())),
            "lines_with_warnings": self.lines_with_warnings,
            "changed_text": self.changed_text,
        }


def totals(paths: StudioPaths) -> list[LangTotals]:
    store = Store(paths.recordings)
    exclusions = eval_exclusions(paths.evals)
    out: list[LangTotals] = []
    for lang in LANGS:
        base = load_script(paths.scripts, lang, exclusions)
        for speaker in store.speakers():
            if not store.lang_dir(speaker, lang).is_dir():
                continue
            script = apply_edits(base, store.edits(speaker, lang), exclusions)
            texts = {line.id: line.text for line in script.lines}
            corpus = {line.id: line for line in script.lines if line.corpus}
            t = LangTotals(lang=lang, speaker=speaker)
            t.script_lines = len(script.recordable)
            t.excluded_lines = len(script.lines) - t.script_lines
            for line_id, entry in store.line_status(speaker, lang).items():
                t.takes += len(entry["takes"])
                if entry["status"] == "skipped":
                    t.skipped_lines += 1
                accepted = entry["accepted"]
                if accepted is None:
                    continue
                t.accepted_lines += 1
                t.accepted_seconds += float(accepted["duration_s"])
                t.speech_seconds += speech_seconds(accepted)
                if line_id in corpus:
                    t.corpus_lines += 1
                    t.edited_lines += corpus[line_id].original_text is not None
                t.sample_rates.add(int(accepted["sample_rate"]))
                t.warnings.update(accepted.get("warnings") or [])
                t.lines_with_warnings += bool(accepted.get("warnings"))
                if texts.get(line_id) != accepted["text"]:
                    t.changed_text += 1
            out.append(t)
    return out


def render(rows: list[LangTotals]) -> str:
    if not rows:
        return "No recordings yet."
    lines: list[str] = []
    for lang in LANGS:
        mine = [r for r in rows if r.lang == lang]
        if not mine:
            continue
        lines.append(f"{LANGS[lang]['name']} ({lang})")
        for r in mine:
            rates = ", ".join(f"{x} Hz" for x in sorted(r.sample_rates)) or "-"
            warn = ", ".join(f"{k} {v}" for k, v in sorted(r.warnings.items())) or "none"
            lines += [
                f"  speaker {r.speaker}",
                f"    accepted lines   {r.accepted_lines} / {r.script_lines}"
                + (f"  ({r.excluded_lines} eval-set lines excluded)" if r.excluded_lines else ""),
                f"    speech minutes   {r.speech_minutes:.1f}  (silence trimmed; raw "
                f"{r.minutes:.1f})",
                *(f"    goal {g:>2} min      {bar(r.speech_minutes, g)}" for g in GOALS_MINUTES),
                f"    skipped lines    {r.skipped_lines}",
                f"    takes recorded   {r.takes}",
                f"    sample rates     {rates}"
                + ("  (mixed: resample before training)" if len(r.sample_rates) > 1 else ""),
                f"    QC warnings      {r.lines_with_warnings} accepted lines ({warn})",
            ]
            if r.corpus_lines:
                lines.append(
                    f"    corpus lines     {r.corpus_lines} accepted ({r.edited_lines} with your "
                    "edited text)"
                )
            if r.changed_text:
                lines.append(
                    f"    text changed     {r.changed_text} accepted takes no longer match "
                    "their script line (re-record or check)"
                )
        if len(mine) > 1:
            lines.append(
                f"  all speakers: {sum(r.accepted_lines for r in mine)} lines, "
                f"{sum(r.speech_minutes for r in mine):.1f} minutes of speech "
                f"({sum(r.minutes for r in mine):.1f} raw)"
            )
    return "\n".join(lines)
