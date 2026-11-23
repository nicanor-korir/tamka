"""M6-03: eval runs in the database, routes, and the public /quality API.

The run records here are synthetic test fixtures (numbers made up for the test); real runs come
from `ml/tamka_ml/evals/run.py` and live in evals/results/.
"""

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.orm import Session

from tamka.admin.__main__ import grant
from tamka.evals.load import EvalLoadError, load_results, main
from tamka.models import Guest, Item, Lesson, ModelRoute, Report, TrustStatus, Unit
from tamka.storage import InMemoryObjectStore
from tests.dbutil import loaded_template, scratch_database
from tests.test_lessons_api import make_client
from tests.test_trust import CONTENT

pytestmark = pytest.mark.usefixtures("require_db")


def result(
    system: str, pair: str, metric: str, value: float | None, split: str = "smoke"
) -> dict[str, Any]:
    ok = value is not None
    return {
        "system_id": system,
        "lang_pair": pair,
        "split": split,
        "set": f"{pair}/{split}",
        "task": "translate",
        "n": 5,
        "metric": metric,
        "status": "ok" if ok else "unsupported",
        "value": value,
        "ci": [value - 5, value + 5] if value is not None else None,
        **({"ref_in_lexicon": 1.0} if system == "dict-baseline" else {}),
    }


def run_record(run_id: str = "2026-11-23T030000Z-abc1234", **extra: Any) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "created_at": "2026-11-23T03:00:00+00:00",
        "git_sha": "abc1234" + "0" * 33,
        "git_dirty": False,
        "sets_manifest_sha": "f" * 64,
        "sets_frozen": True,
        "sets": [],
        "config": {"seed": 13, "systems": {"dict-baseline": {"kind": "dict"}}},
        "hardware": {"cpus": 4},
        "timings_s": {"dict-baseline": 0.01},
        "results": [
            result("dict-baseline", "en-sw", "chrf++", 100.0),
            result("nllb-600m-zs", "en-sw", "chrf++", 41.5),
            result("nllb-600m-zs", "sw-kln-nandi", "chrf++", None),
        ],
        "outputs": [],
        **extra,
    }


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_evals_tpl", CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_evals", template=template) as url:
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


def write(tmp_path: Path, record: dict[str, Any]) -> Path:
    path = tmp_path / f"{record['run_id']}.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def test_no_runs_yet(api: TestClient, db: Session) -> None:
    body = api.get("/v1/quality").json()
    assert body["latest"] == {"run": None, "results": [], "routes": []}
    assert body["headline_split"] is None
    verified = db.scalar(select(func.count()).where(Item.trust == TrustStatus.verified)) or 0
    assert body["kpis"]["verified_items"] == verified and verified > 0
    assert body["kpis"]["reviewer_agreement_kappa"] is None
    assert body["kpis"]["auto_check_reject_share"] is None
    assert {r["lang"] for r in body["reviewers"]} >= {"sw", "ki", "kln-nandi"}
    assert all(r["lead"] == 0 and r["regular"] == 0 for r in body["reviewers"])


def test_import_and_read_back(api: TestClient, db: Session, tmp_path: Path) -> None:
    report = load_results(db, write(tmp_path, run_record()))
    db.commit()
    assert report.imported == ["2026-11-23T030000Z-abc1234"] and report.routes == []
    latest = api.get("/v1/evals/latest").json()
    assert latest["run"]["id"] == "2026-11-23T030000Z-abc1234"
    rows = {(r["system_id"], r["lang_pair"]): r for r in latest["results"]}
    assert rows[("nllb-600m-zs", "en-sw")]["ci"] == [36.5, 46.5]
    kln = rows[("nllb-600m-zs", "sw-kln-nandi")]
    assert (kln["status"], kln["value"], kln["ci"]) == ("unsupported", None, None)
    assert rows[("dict-baseline", "en-sw")]["ref_in_lexicon"] == 1.0
    assert api.get("/v1/quality").json()["headline_split"] == "smoke"
    full = api.get("/v1/evals/runs/2026-11-23T030000Z-abc1234").json()
    assert full["config"]["seed"] == 13 and full["hardware"] == {"cpus": 4}
    assert api.get("/v1/evals/runs/nope").status_code == 404


def test_runs_are_immutable_and_drafts_refused(db: Session, tmp_path: Path) -> None:
    path = write(tmp_path, run_record())
    load_results(db, path)
    assert load_results(db, path).skipped == ["2026-11-23T030000Z-abc1234"]
    changed = run_record(config={"seed": 14})
    with pytest.raises(EvalLoadError, match="different content"):
        load_results(db, write(tmp_path, changed))
    with pytest.raises(EvalLoadError, match="not frozen"):
        load_results(db, write(tmp_path, run_record("draft", sets_frozen=False)))


def test_routes_come_from_clean_or_heldout_never_smoke_or_the_floor(
    db: Session, tmp_path: Path
) -> None:
    record = run_record()
    record["results"] += [
        result("dict-baseline", "en-ki", "chrf++", 90.0, "clean"),
        result("nllb-600m-zs", "en-ki", "chrf++", 30.0, "clean"),
        result("llm-fewshot-rag", "en-ki", "chrf++", 35.0, "public-heldout"),
    ]
    report = load_results(db, write(tmp_path, record))
    assert report.routes == [("ki", "translate", "nllb-600m-zs")]  # clean beats held-out
    assert db.scalars(select(ModelRoute.lang)).all() == ["ki"]


def test_latest_is_the_newest_run(api: TestClient, db: Session, tmp_path: Path) -> None:
    load_results(db, write(tmp_path, run_record()))
    newer = run_record("2026-11-24T030000Z-def5678", created_at="2026-11-24T03:00:00+00:00")
    newer["results"] = [result("nllb-600m-zs", "en-sw", "chrf++", 42.0, "clean")]
    load_results(db, write(tmp_path, newer))
    db.commit()
    body = api.get("/v1/quality").json()
    assert body["latest"]["run"]["id"] == "2026-11-24T030000Z-def5678"
    assert body["headline_split"] == "clean"


def test_reviewer_counts_are_counts_only(api: TestClient, db: Session) -> None:
    grant(db, "lead@example.com", "reviewer", "sw", "standard", lead=True)
    grant(db, "a@example.com", "reviewer", "sw", "standard")
    grant(db, "a@example.com", "reviewer", "sw", "coastal")  # one person, two dialects
    grant(db, "b@example.com", "reviewer", "ki", "standard")
    db.commit()
    body = api.get("/v1/quality").json()
    by_lang = {r["lang"]: (r["lead"], r["regular"]) for r in body["reviewers"]}
    assert by_lang["sw"] == (1, 1) and by_lang["ki"] == (0, 1) and by_lang["kln-nandi"] == (0, 0)
    assert "example.com" not in json.dumps(body)


def test_verified_items_per_language(api: TestClient, db: Session) -> None:
    body = api.get("/v1/quality").json()
    expected = dict(
        db.execute(
            select(Unit.lang, func.count(Item.id))
            .join(Lesson, Lesson.unit_id == Unit.id)
            .join(Item, Item.lesson_id == Lesson.id)
            .where(Item.trust == TrustStatus.verified)
            .group_by(Unit.lang)
        ).all()
    )
    got = {r["lang"]: r["verified_items"] for r in body["reviewers"]}
    assert got == {lang: expected.get(lang, 0) for lang in got}
    assert sum(got.values()) == body["kpis"]["verified_items"] > 0
    assert sum(1 for v in got.values() if v) == body["kpis"]["verified_languages"]


def test_reported_share(api: TestClient, db: Session) -> None:
    item = db.scalars(select(Item).where(Item.trust == TrustStatus.verified)).first()
    assert item is not None
    guest = Guest()
    db.add(guest)
    db.flush()
    db.add(Report(item_id=item.id, guest_id=guest.id, reason="unnatural"))
    db.commit()
    kpis = api.get("/v1/quality").json()["kpis"]
    assert kpis["reported_share_30d"] == pytest.approx(1 / kpis["verified_items"], abs=1e-4)


def test_cli(engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, run_record())
    monkeypatch.setattr("tamka.evals.load.get_engine", lambda: engine)
    assert main([str(tmp_path)]) == 0
    assert main([str(tmp_path)]) == 0  # idempotent
    bad = copy.deepcopy(run_record("draft", sets_frozen=False))
    write(tmp_path, bad)
    assert main([str(tmp_path)]) == 1
