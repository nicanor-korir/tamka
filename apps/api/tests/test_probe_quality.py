"""P6: word-knowledge probe runs, the public held-out results and the candidate runs on /quality.

The records here are synthetic test fixtures (verdicts and numbers made up for the test, words are
placeholders); real ones come from `ml/tamka_ml/evals/probe.py` and `run.py` in evals/results/.
"""

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from tamka.evals.candidates import wilson
from tamka.evals.load import load_results, main
from tamka.evals.probe import (
    MIN_PROBED,
    TARGET_PROBED,
    ProbeLoadError,
    ProbeStats,
    import_probe,
)
from tamka.storage import InMemoryObjectStore
from tests.dbutil import loaded_template, scratch_database
from tests.test_evals import result, run_record, write
from tests.test_lessons_api import make_client
from tests.test_trust import CONTENT

PROBE_ID = "probe-2026-11-24T1400Z-c0ffee"


@pytest.fixture(scope="module")
def template(require_db: None) -> Iterator[str]:
    with loaded_template("tamka_test_probe_tpl", CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_probe", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


@pytest.fixture
def api(engine: Engine) -> TestClient:
    return make_client(engine, InMemoryObjectStore(), pending=False)


def word(i: int, lang: str, verdict: str) -> dict[str, Any]:
    return {
        "lexeme_id": f"{lang}.zz{i}",
        "lang": lang,
        "text": f"zzword{i}",
        "gloss_en": "a placeholder",
        "answer": "I don't know" if verdict == "abstained" else "a placeholder",
        "raw": "",
        "stop_reason": "end_turn",
        "verdict": verdict,
        "verdict_source": "auto",
        "auto": {"verdict": verdict, "rule": "match", "explanation": "test"},
    }


def probe_record(
    run_id: str = PROBE_ID,
    created_at: str = "2026-11-24T14:00:00+00:00",
    plan: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    plan = plan or {
        "sw": ["correct"] * 18 + ["partial"] * 3 + ["wrong"] * 2 + ["abstained"] * 2,
        "kln-nandi": ["abstained"] * 5,
    }
    words = [word(i, lang, v) for lang, verdicts in plan.items() for i, v in enumerate(verdicts)]
    summary = {
        lang: {
            "n": len(verdicts),
            **{v: verdicts.count(v) for v in ("correct", "partial", "wrong", "abstained")},
            "refusals": 0,
            "truncated": 0,
            "labelled": 0,
        }
        for lang, verdicts in plan.items()
    }
    return {
        "kind": "word-probe",
        "version": 1,
        "run_id": run_id,
        "created_at": created_at,
        "git_sha": "c0ffee" + "0" * 34,
        "git_dirty": False,
        "model": "claude-haiku-5-5",
        "summary": summary,
        "words": words,
        "candidate_runs": [
            {"run_id": "r1", "created_at": "2026-11-24T13:14:00+00:00", "lang": "sw",
             "topic": "greetings", "model": "claude-haiku-5-5", "proposed": 27, "accepted": 27},
            {"run_id": "r2", "created_at": "2026-11-24T13:16:00+00:00", "lang": "kln-nandi",
             "topic": "greetings", "model": "claude-haiku-5-5", "proposed": 0, "accepted": 0},
        ],
    }  # fmt: skip


def test_no_probe_yet(api: TestClient) -> None:
    body = api.get("/v1/quality").json()
    assert [p["lang"] for p in body["word_probe"]] == ["sw", "kln-nandi"]
    for p in body["word_probe"]:
        assert p["run_id"] is None and p["n"] == 0 and p["measured"] is False
        assert all(v["words"] == 0 and v["share"] is None for v in p["verdicts"])
    assert body["candidate_runs"] == [] and body["public_heldout"] == []


def test_probe_counts_always_shares_from_20(
    api: TestClient,
    db: Session,
    tmp_path: Path,
) -> None:
    report = load_results(db, write(tmp_path, probe_record()))
    db.commit()
    assert report.probes == [PROBE_ID] and report.imported == [] and report.routes == []
    body = api.get("/v1/quality").json()
    sw, nandi = body["word_probe"]
    assert (sw["lang"], sw["n"], sw["measured"], sw["min_n"]) == ("sw", 25, True, MIN_PROBED)
    # The bar (20 for now) and its target (100, owner decision 2026-11-24) are sent to /quality.
    assert nandi["min_n"] <= nandi["target_n"] == TARGET_PROBED
    assert sw["run_id"] == PROBE_ID and sw["model"] == "claude-haiku-5-5"
    correct = next(v for v in sw["verdicts"] if v["verdict"] == "correct")
    assert correct["words"] == 18 and correct["share"] == 0.72
    assert correct["ci"] == [round(x, 4) for x in wilson(18, 25)]
    # Nandi: 5 words, all abstained: counts shown, no share or interval below 20.
    assert nandi["n"] == 5 and nandi["measured"] is False
    abstained = next(v for v in nandi["verdicts"] if v["verdict"] == "abstained")
    assert abstained == {"verdict": "abstained", "words": 5, "share": None, "ci": None}
    runs = body["candidate_runs"]
    assert [(r["lang"], r["topic"], r["proposed"]) for r in runs] == [
        ("sw", "greetings", 27),
        ("kln-nandi", "greetings", 0),
    ]
    assert runs[1]["run_id"] == "r2" and runs[1]["model"] == "claude-haiku-5-5"


def test_a_newer_run_of_one_language_keeps_the_other(
    api: TestClient,
    db: Session,
    tmp_path: Path,
) -> None:
    load_results(db, write(tmp_path, probe_record()))
    newer = probe_record(
        "probe-2026-11-25T1400Z-c0ffee",
        "2026-11-25T14:00:00+00:00",
        {"sw": ["correct"] * 20},
    )
    newer["candidate_runs"] = []
    load_results(db, write(tmp_path, newer))
    db.commit()
    sw, nandi = api.get("/v1/quality").json()["word_probe"]
    assert sw["run_id"] == "probe-2026-11-25T1400Z-c0ffee" and sw["n"] == 20
    assert nandi["run_id"] == PROBE_ID and nandi["n"] == 5


def test_probe_runs_are_immutable_and_checked(db: Session, tmp_path: Path) -> None:
    path = write(tmp_path, probe_record())
    load_results(db, path)
    assert load_results(db, path).skipped == [PROBE_ID]
    changed = probe_record()
    changed["model"] = "claude-opus-5-5"
    with pytest.raises(ProbeLoadError, match="different content"):
        import_probe(db, changed)
    bad = probe_record("probe-x")
    bad["summary"]["sw"]["correct"] += 1
    with pytest.raises(ProbeLoadError, match="disagrees"):
        import_probe(db, bad)
    bad = probe_record("probe-y")
    bad["words"][0]["verdict"] = "great"
    with pytest.raises(ProbeLoadError, match="unknown verdict"):
        import_probe(db, bad)
    with pytest.raises(ProbeLoadError, match="starts with 'probe-'"):
        import_probe(db, probe_record("2026-11-24T1400Z-c0ffee"))
    with pytest.raises(ProbeLoadError, match="v1"):
        import_probe(db, probe_record("probe-z") | {"version": 2})


def test_public_heldout_survives_a_newer_smoke_run(
    api: TestClient,
    db: Session,
    tmp_path: Path,
) -> None:
    heldout = run_record("2026-11-24T150000Z-aaa1111", created_at="2026-11-24T15:00:00+00:00")
    heldout["results"] = [
        result("llm-fewshot-rag", "sw-kln", "chrf++", 30.0, "public-heldout"),
        result("dict-baseline", "sw-kln", "chrf++", 11.0, "public-heldout"),
        result("nllb-600m-zs", "sw-kln", "chrf++", None, "public-heldout"),
    ]
    load_results(db, write(tmp_path, heldout))
    smoke = run_record("2026-11-25T030000Z-bbb2222", created_at="2026-11-25T03:00:00+00:00")
    load_results(db, write(tmp_path, smoke))
    db.commit()
    body = api.get("/v1/quality").json()
    assert body["latest"]["run"]["id"] == "2026-11-25T030000Z-bbb2222"
    assert body["headline_split"] == "public-heldout"
    rows = {r["system_id"]: r for r in body["public_heldout"]}
    assert set(rows) == {"llm-fewshot-rag", "dict-baseline", "nllb-600m-zs"}
    assert rows["llm-fewshot-rag"]["run_id"] == "2026-11-24T150000Z-aaa1111"
    assert rows["llm-fewshot-rag"]["value"] == 30.0 and rows["llm-fewshot-rag"]["n"] == 5
    assert rows["nllb-600m-zs"]["status"] == "unsupported"
    # A newer held-out run of one system replaces only that system's row.
    newer = run_record("2026-11-26T150000Z-ccc3333", created_at="2026-11-26T15:00:00+00:00")
    newer["results"] = [result("dict-baseline", "sw-kln", "chrf++", 12.0, "public-heldout")]
    load_results(db, write(tmp_path, newer))
    db.commit()
    rows = {r["system_id"]: r for r in api.get("/v1/quality").json()["public_heldout"]}
    assert rows["dict-baseline"]["value"] == 12.0
    assert rows["llm-fewshot-rag"]["run_id"] == "2026-11-24T150000Z-aaa1111"


def test_cli_imports_probes_from_the_results_dir(
    engine: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write(tmp_path, run_record())
    write(tmp_path, probe_record())
    monkeypatch.setattr("tamka.evals.load.get_engine", lambda: engine)
    assert main([str(tmp_path)]) == 0
    assert "imported 1 run(s) and 1 probe run(s)" in capsys.readouterr().out
    bad = copy.deepcopy(probe_record("probe-bad"))
    bad["summary"]["sw"]["n"] = 99
    (tmp_path / "probe-bad.json").write_text(json.dumps(bad), encoding="utf-8")
    assert main([str(tmp_path)]) == 1


def test_probe_stats_without_a_database() -> None:
    s = ProbeStats("sw", "Kiswahili", counts={"correct": 1, "partial": 0, "wrong": 0,
                                              "abstained": 1})  # fmt: skip
    out = s.as_dict()
    assert out["n"] == 2 and out["measured"] is False
    assert [v["share"] for v in out["verdicts"]] == [None] * 4
