"""The research GPU budget ledger, `research/voices/budget.json`, and the guard that reads it.

    python -m tamka_voices.budget                                  # what's spent and what's left
    python -m tamka_voices.budget add --usd 1.20 --note "..."      # a bill or a cost from notes
    python -m tamka_voices.budget settle --run sw-own-v1 --usd 2.05   # replace a run's estimate

The cap ($25 for all research GPU time, owner) and every spend live in one committed JSON file.
`spent` entries come from a bill or the run notes; `estimate` entries are written by a run on the
pod while it goes (one per run, updated in place), and count against the cap until the bill
replaces them (`settle`). A run refuses to start when its estimate is more than what is left.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tamka_voices import VOICES_DIR

DEFAULT_LEDGER = VOICES_DIR / "budget.json"
KINDS = ("spent", "estimate")


class BudgetError(RuntimeError):
    """A run would go over the research budget, or the ledger is malformed."""


@dataclass
class Ledger:
    path: Path
    cap_usd: float
    entries: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def spent_usd(self) -> float:
        return round(sum(float(e["usd"]) for e in self.entries if e["kind"] == "spent"), 2)

    @property
    def estimated_usd(self) -> float:
        return round(sum(float(e["usd"]) for e in self.entries if e["kind"] == "estimate"), 2)

    @property
    def remaining_usd(self) -> float:
        return round(self.cap_usd - self.spent_usd - self.estimated_usd, 2)

    def check(self, estimate_usd: float, what: str, run_id: str | None = None) -> None:
        """Refuse `what` if `estimate_usd` is more than what's left.

        A run's own earlier estimate (a resumed run) is not counted twice: it is set aside and the
        new estimate covers the whole run.
        """
        own = 0.0
        if run_id is not None:
            entry = self._find(f"run:{run_id}")
            if entry is not None and entry["kind"] == "estimate":
                own = float(entry["usd"])
        left = round(self.remaining_usd + own, 2)
        if estimate_usd > left:
            raise BudgetError(
                f"{what}: estimated ${estimate_usd:.2f} is more than the ${left:.2f} left of the "
                f"${self.cap_usd:.2f} research budget (spent ${self.spent_usd:.2f}, open estimates "
                f"${self.estimated_usd - own:.2f}; {self.path.name}). Lower budget.max_gpu_hours "
                "or the price in the config, or ask the owner to raise the cap."
            )

    def _find(self, entry_id: str) -> dict[str, Any] | None:
        return next((e for e in self.entries if e["id"] == entry_id), None)

    def record_estimate(self, run_id: str, usd: float, hours: float, note: str) -> None:
        """Create or update the estimate entry of a run (`run:<run id>`)."""
        entry_id = f"run:{run_id}"
        entry = self._find(entry_id)
        if entry is not None and entry["kind"] == "spent":
            raise BudgetError(f"{entry_id} is already settled; use a new run_name")
        new = {
            "id": entry_id,
            "date": _today(),
            "kind": "estimate",
            "usd": round(usd, 2),
            "hours": round(hours, 3),
            "note": note,
        }
        if entry is None:
            self.entries.append(new)
        else:
            entry.update(new)

    def settle(self, run_id: str, usd: float, note: str = "") -> None:
        """Replace a run's estimate with what the bill says."""
        entry = self._find(f"run:{run_id}")
        if entry is None:
            raise BudgetError(f"no entry for run {run_id!r} in {self.path.name}")
        entry["kind"] = "spent"
        entry["usd"] = round(usd, 2)
        entry["date"] = _today()
        if note:
            entry["note"] = note

    def add(self, usd: float, note: str, entry_id: str | None = None) -> None:
        entry_id = entry_id or f"{_today()}-{len(self.entries) + 1}"
        if self._find(entry_id) is not None:
            raise BudgetError(f"entry {entry_id!r} already exists")
        self.entries.append(
            {"id": entry_id, "date": _today(), "kind": "spent", "usd": round(usd, 2), "note": note}
        )

    def save(self) -> None:
        data = {**self.raw, "cap_usd": self.cap_usd, "entries": self.entries}
        tmp = self.path.with_name(self.path.name + ".part")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def render(self) -> str:
        lines = [f"Research GPU budget ({self.path.name}): cap ${self.cap_usd:.2f}"]
        for e in self.entries:
            lines.append(f"  {e['date']}  {e['kind']:<8} ${float(e['usd']):>6.2f}  {e['id']}")
        lines.append(
            f"  spent ${self.spent_usd:.2f}, open estimates ${self.estimated_usd:.2f}, "
            f"left ${self.remaining_usd:.2f}"
        )
        return "\n".join(lines)


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


def load_ledger(path: Path = DEFAULT_LEDGER) -> Ledger:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise BudgetError(f"no budget ledger at {path}: every GPU run needs one") from exc
    except json.JSONDecodeError as exc:
        raise BudgetError(f"{path.name}: not valid JSON ({exc})") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("entries"), list):
        raise BudgetError(f"{path.name}: expected an object with an entries list")
    cap = raw.get("cap_usd")
    if isinstance(cap, bool) or not isinstance(cap, int | float) or cap <= 0:
        raise BudgetError(f"{path.name}: cap_usd must be a positive number")
    ids: set[str] = set()
    for n, e in enumerate(raw["entries"]):
        where = f"{path.name}: entries[{n}]"
        if not isinstance(e, dict) or not {"id", "date", "kind", "usd"} <= set(e):
            raise BudgetError(f"{where}: needs id, date, kind and usd")
        if e["kind"] not in KINDS:
            raise BudgetError(f"{where}: kind must be one of {', '.join(KINDS)}")
        usd = e["usd"]
        if isinstance(usd, bool) or not isinstance(usd, int | float) or usd < 0:
            raise BudgetError(f"{where}: usd must be a number >= 0")
        if e["id"] in ids:
            raise BudgetError(f"{where}: duplicate id {e['id']!r}")
        ids.add(e["id"])
    return Ledger(path=path, cap_usd=float(cap), entries=raw["entries"], raw=raw)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    sub = ap.add_subparsers(dest="command")
    p_add = sub.add_parser("add", help="record money spent (a bill)")
    p_add.add_argument("--usd", type=float, required=True)
    p_add.add_argument("--note", required=True)
    p_add.add_argument("--id")
    p_settle = sub.add_parser("settle", help="replace a run's estimate with the bill")
    p_settle.add_argument("--run", required=True)
    p_settle.add_argument("--usd", type=float, required=True)
    p_settle.add_argument("--note", default="")
    args = ap.parse_args(argv)
    try:
        ledger = load_ledger(args.ledger)
        if args.command == "add":
            ledger.add(args.usd, args.note, args.id)
            ledger.save()
        elif args.command == "settle":
            ledger.settle(args.run, args.usd, args.note)
            ledger.save()
    except BudgetError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(ledger.render())
    return 0


if __name__ == "__main__":
    sys.exit(main())
