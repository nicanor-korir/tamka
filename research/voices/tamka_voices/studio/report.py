"""`studio report`: per-language totals, the numbers to check before any training run."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from tamka_voices.studio import LANGS, StudioPaths
from tamka_voices.studio.scripts import eval_exclusions, load_script
from tamka_voices.studio.store import Store


@dataclass
class LangTotals:
    lang: str
    speaker: str
    script_lines: int = 0  # recordable lines (eval-set lines excluded)
    excluded_lines: int = 0
    accepted_lines: int = 0
    skipped_lines: int = 0
    accepted_seconds: float = 0.0
    takes: int = 0
    sample_rates: set[int] = field(default_factory=set)
    warnings: Counter[str] = field(default_factory=Counter)  # over accepted takes
    lines_with_warnings: int = 0
    changed_text: int = 0  # accepted takes whose script line now reads differently

    @property
    def minutes(self) -> float:
        return self.accepted_seconds / 60

    def to_json(self) -> dict[str, Any]:
        return {
            "lang": self.lang,
            "speaker": self.speaker,
            "script_lines": self.script_lines,
            "excluded_lines": self.excluded_lines,
            "accepted_lines": self.accepted_lines,
            "skipped_lines": self.skipped_lines,
            "accepted_minutes": round(self.minutes, 2),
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
        script = load_script(paths.scripts, lang, exclusions)
        texts = {line.id: line.text for line in script.lines}
        for speaker in store.speakers():
            if not store.lang_dir(speaker, lang).is_dir():
                continue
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
                f"    accepted minutes {r.minutes:.1f}",
                f"    skipped lines    {r.skipped_lines}",
                f"    takes recorded   {r.takes}",
                f"    sample rates     {rates}"
                + ("  (mixed: resample before training)" if len(r.sample_rates) > 1 else ""),
                f"    QC warnings      {r.lines_with_warnings} accepted lines ({warn})",
            ]
            if r.changed_text:
                lines.append(
                    f"    text changed     {r.changed_text} accepted takes no longer match "
                    "their script line (re-record or check)"
                )
        if len(mine) > 1:
            lines.append(
                f"  all speakers: {sum(r.accepted_lines for r in mine)} lines, "
                f"{sum(r.minutes for r in mine):.1f} minutes"
            )
    return "\n".join(lines)
