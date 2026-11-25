"""research/voices/budget.json and the guard: a run that doesn't fit is refused (R-09)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tamka_voices import VOICES_DIR
from tamka_voices.budget import BudgetError, Ledger, load_ledger, main


@pytest.fixture
def ledger(tmp_path: Path) -> Ledger:
    path = tmp_path / "budget.json"
    shutil.copy(VOICES_DIR / "budget.json", path)
    return load_ledger(path)


def test_committed_ledger_starts_at_the_cap_minus_step_4() -> None:
    real = load_ledger(VOICES_DIR / "budget.json")
    assert real.cap_usd == 25.0
    assert real.spent_usd == 0.85  # the Step 4 pod (docs/12)
    assert real.estimated_usd == 0.0
    assert real.remaining_usd == 24.15


def test_guard_refuses_over_budget(ledger: Ledger) -> None:
    ledger.check(24.15, "run a")  # exactly what's left is fine
    with pytest.raises(BudgetError, match=r"estimated \$24\.16 is more than the \$24\.15 left"):
        ledger.check(24.16, "run a")


def test_estimates_count_until_settled(ledger: Ledger) -> None:
    ledger.record_estimate("sw-own-v1", 2.23, 2.5, "planned")
    assert ledger.remaining_usd == 21.92
    # A resumed run's own estimate isn't counted twice.
    ledger.check(24.15, "resume", run_id="sw-own-v1")
    with pytest.raises(BudgetError):
        ledger.check(24.15, "another run", run_id="other")
    ledger.record_estimate("sw-own-v1", 1.80, 2.0, "measured")  # updated in place
    assert [e["id"] for e in ledger.entries].count("run:sw-own-v1") == 1
    assert ledger.remaining_usd == 22.35
    ledger.settle("sw-own-v1", 1.95, "Runpod bill")
    assert ledger.spent_usd == 2.80 and ledger.estimated_usd == 0.0
    with pytest.raises(BudgetError, match="already settled"):
        ledger.record_estimate("sw-own-v1", 1.0, 1.0, "again")
    ledger.save()
    again = load_ledger(ledger.path)
    assert again.remaining_usd == 22.20


def test_malformed_ledgers(tmp_path: Path) -> None:
    path = tmp_path / "b.json"
    with pytest.raises(BudgetError, match="no budget ledger"):
        load_ledger(path)
    for bad in (
        {"cap_usd": 0, "entries": []},
        {"cap_usd": 25, "entries": [{"id": "a", "date": "d", "kind": "gift", "usd": 1}]},
        {"cap_usd": 25, "entries": [{"id": "a", "date": "d", "kind": "spent", "usd": -1}]},
        {"cap_usd": 25, "entries": [{"id": "a", "date": "d", "kind": "spent"}]},
        {
            "cap_usd": 25,
            "entries": [
                {"id": "a", "date": "d", "kind": "spent", "usd": 1},
                {"id": "a", "date": "d", "kind": "spent", "usd": 1},
            ],
        },
    ):
        path.write_text(json.dumps(bad), "utf-8")
        with pytest.raises(BudgetError):
            load_ledger(path)


def test_cli(ledger: Ledger, capsys: pytest.CaptureFixture[str]) -> None:
    path = str(ledger.path)
    assert main(["--ledger", path]) == 0
    assert "left $24.15" in capsys.readouterr().out
    assert main(["--ledger", path, "add", "--usd", "1.10", "--note", "a bill", "--id", "x"]) == 0
    assert "left $23.05" in capsys.readouterr().out
    assert main(["--ledger", path, "settle", "--run", "nope", "--usd", "1"]) == 2
