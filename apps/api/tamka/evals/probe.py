"""Word-knowledge probe runs in the database and on /quality (P6; docs/06 → Word-knowledge probe).

`python -m tamka_ml.evals.probe` asks the model the English meaning of every verified word (the
gloss is never shown) and scores each answer against the gloss with deterministic rules: correct,
partial, wrong or abstained. Its record (`evals/results/probe-<id>.json`, `kind: "word-probe"`) is
imported by `python -m tamka.evals.load` with the eval runs, once per run id.

/quality shows, per language (`sw` and `kln-nandi` always), the newest run that probed it: n and
the count of each verdict, always (they are counts, not estimates); each verdict's share with a
95% Wilson score interval only once n ≥ `MIN_PROBED` (20 words: below that an interval is wider
than ±0.2 and says little); before that "Not measured yet". `MIN_PROBED` is the one place the bar
is set: 20 for now, raised to `TARGET_PROBED` (100) as more words are verified (owner decision
2026-11-24); /quality says so while the two differ. Also the P3 candidate runs the newest
probe record carries (how many words the model proposed per language and topic: 0 proposed means
the model abstained from the whole topic).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.evals.candidates import wilson
from tamka.models import Language, WordProbeRun

KIND = "word-probe"
VERSION = 1
# Shares and intervals from this many probed words. Owner, 2026-11-24: "20 is okay for now only",
# the target is 100. Raising the bar is this one line (the API, docs and /quality read it).
MIN_PROBED = 20
TARGET_PROBED = 100
VERDICTS = ("correct", "partial", "wrong", "abstained")
PROBE_LANGS = ("sw", "kln-nandi")  # always listed (owner direction 2026-11-23)


class ProbeLoadError(ValueError):
    pass


def is_probe(record: dict[str, Any]) -> bool:
    return record.get("kind") == KIND


def _check(record: dict[str, Any]) -> None:
    run_id = record.get("run_id", "?")
    if record.get("version") != VERSION:
        raise ProbeLoadError(f"{run_id}: not a {KIND} v{VERSION} record")
    if not str(run_id).startswith("probe-"):
        raise ProbeLoadError(f"{run_id}: a probe run id starts with 'probe-'")
    for key in ("created_at", "model", "summary", "words"):
        if key not in record:
            raise ProbeLoadError(f"{run_id}: missing {key}")
    for word in record["words"]:
        if word.get("verdict") not in VERDICTS:
            raise ProbeLoadError(f"{run_id}: unknown verdict {word.get('verdict')!r}")
    for lang, s in record["summary"].items():
        mine = [w for w in record["words"] if w.get("lang") == lang]
        if s.get("n") != len(mine) or sum(s.get(v, 0) for v in VERDICTS) != len(mine):
            raise ProbeLoadError(f"{run_id}: the {lang} summary disagrees with its words")
        for v in VERDICTS:
            if s.get(v, 0) != sum(w["verdict"] == v for w in mine):
                raise ProbeLoadError(f"{run_id}: the {lang} {v} count disagrees with its words")


def import_probe(db: Session, record: dict[str, Any]) -> bool:
    """Insert one probe run. False when it is already there (unchanged)."""
    _check(record)
    run_id = record["run_id"]
    existing = db.get(WordProbeRun, run_id)
    if existing is not None:
        if existing.record != record:
            raise ProbeLoadError(f"{run_id}: already imported with different content")
        return False
    db.add(
        WordProbeRun(
            id=run_id,
            created_at=datetime.fromisoformat(record["created_at"]),
            model=record["model"],
            record=record,
        )
    )
    db.flush()
    return True


@dataclass
class ProbeStats:
    lang: str
    name: str
    run_id: str | None = None
    created_at: datetime | None = None
    model: str | None = None
    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys(VERDICTS, 0))
    refusals: int = 0
    truncated: int = 0
    labelled: int = 0

    @property
    def n(self) -> int:
        return sum(self.counts.values())

    @property
    def measured(self) -> bool:
        return self.n >= MIN_PROBED

    def as_dict(self) -> dict[str, Any]:
        measured, n = self.measured, self.n
        verdicts = []
        for v in VERDICTS:
            k = self.counts[v]
            verdicts.append(
                {
                    "verdict": v,
                    "words": k,
                    "share": round(k / n, 4) if measured else None,
                    "ci": tuple(round(x, 4) for x in wilson(k, n)) if measured else None,
                }
            )
        return {
            "lang": self.lang,
            "name": self.name,
            "run_id": self.run_id,
            "created_at": self.created_at,
            "model": self.model,
            "n": n,
            "min_n": MIN_PROBED,
            "target_n": TARGET_PROBED,
            "measured": measured,
            "verdicts": verdicts,
            "refusals": self.refusals,
            "truncated": self.truncated,
            "labelled": self.labelled,
        }


def _runs(db: Session) -> list[WordProbeRun]:
    return list(
        db.scalars(select(WordProbeRun).order_by(WordProbeRun.created_at.desc(), WordProbeRun.id))
    )


def probe_stats(db: Session) -> list[ProbeStats]:
    """Per language, the newest run that probed it (sw and kln-nandi first and always)."""
    names = dict(db.execute(select(Language.code, Language.name)).all())
    stats: dict[str, ProbeStats] = {
        lang: ProbeStats(lang, names.get(lang, lang)) for lang in PROBE_LANGS
    }
    for run in _runs(db):
        for lang, s in run.record["summary"].items():
            row = stats.setdefault(lang, ProbeStats(lang, names.get(lang, lang)))
            if row.run_id is not None:
                continue  # a newer run already covers this language
            row.run_id, row.created_at, row.model = run.id, run.created_at, run.model
            row.counts = {v: int(s.get(v, 0)) for v in VERDICTS}
            row.refusals = int(s.get("refusals", 0))
            row.truncated = int(s.get("truncated", 0))
            row.labelled = int(s.get("labelled", 0))
    order = {lang: i for i, lang in enumerate(PROBE_LANGS)}
    return sorted(stats.values(), key=lambda s: (order.get(s.lang, len(order)), s.lang))


def candidate_runs(db: Session) -> list[dict[str, Any]]:
    """The P3 candidate runs listed in the newest probe record (oldest run first)."""
    runs = _runs(db)
    if not runs:
        return []
    names = dict(db.execute(select(Language.code, Language.name)).all())
    out = []
    for r in runs[0].record.get("candidate_runs") or []:
        out.append(
            {
                "run_id": r["run_id"],
                "created_at": r.get("created_at"),
                "lang": r["lang"],
                "name": names.get(r["lang"], r["lang"]),
                "topic": r["topic"],
                "model": r.get("model"),
                "proposed": int(r["proposed"]),
                "accepted": int(r["accepted"]),
            }
        )
    return out
