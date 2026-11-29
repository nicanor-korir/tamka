"""R-13: corpus lines in the studio (edit then record, skip with a dialect label), the second
speaker's consent, speech minutes in `report`, and corpus sentences in `export-clips`.

Placeholder text only ("alpha beta gamma delta"): no Kenyan-language text is written here.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from tamka_voices.studio import StudioPaths
from tamka_voices.studio.export_clips import FORMAT, export_clips
from tamka_voices.studio.report import bar, render, speech_seconds, totals
from tamka_voices.studio.server import StudioApp
from tamka_voices.studio.speakers import add_speaker
from tamka_voices.studio.store import Store
from tests.studio_helpers import PORT, consent, get, make_paths, post_json, post_take, take_wav

LANG = "kln-nandi"
CORPUS = (
    "# a comment\n"
    "id\ttext\tgloss_sw\tsource\tglotlid_niq\n"
    "c-1\talpha beta gamma delta\tmaana moja\tusiu-kalenjin-kiswahili-v1.0.0 (CC BY 4.0)\t0.9000\n"
    "c-2\tepsilon zeta eta theta\tmaana mbili\tusiu-kalenjin-kiswahili-v1.0.0 (CC BY 4.0)\t\n"
)
WORDS = "id\ttext\tgloss_en\tsource\nw-1\tWord one\tfixture\towner\n"


@pytest.fixture
def paths(tmp_path: Path) -> StudioPaths:
    paths = make_paths(tmp_path, {LANG: WORDS})
    (paths.scripts / LANG / "30-corpus-candidates.tsv").write_text(CORPUS, "utf-8")
    return paths


@pytest.fixture
def app(paths: StudioPaths) -> StudioApp:
    return StudioApp(paths, PORT)


def session(app: StudioApp, speaker: str = "owner") -> dict[str, Any]:
    data: dict[str, Any] = get(app, f"/api/session?speaker={speaker}&lang={LANG}").json()
    return data


def line(app: StudioApp, line_id: str) -> dict[str, Any]:
    return next(row for row in session(app)["lines"] if row["id"] == line_id)


def labels(paths: StudioPaths, speaker: str = "owner") -> list[dict[str, Any]]:
    path = paths.recordings / speaker / LANG / "labels.jsonl"
    return [json.loads(raw) for raw in path.read_text("utf-8").splitlines()]


def edit(app: StudioApp, text: str, line_id: str = "c-1") -> Any:
    return post_json(
        app, "/api/edit", {"speaker": "owner", "lang": LANG, "id": line_id, "text": text}
    )


def test_corpus_lines_show_the_kiswahili_meaning_and_score(app: StudioApp) -> None:
    consent(app)
    row = line(app, "c-1")
    assert row["corpus"] is True and row["gloss_sw"] == "maana moja" and row["score"] == 0.9
    assert line(app, "c-2")["score"] is None
    assert line(app, "w-1")["corpus"] is False
    config = get(app, "/api/config").json()
    assert set(config["label_reasons"]) == {"not_nandi", "wrong", "unnatural"}


def test_edit_then_record(app: StudioApp, paths: StudioPaths) -> None:
    assert edit(app, "alpha beta").status == 403  # no consent yet
    consent(app)
    # A take of the corpus text, then an edit: the old take can't be accepted any more.
    assert post_take(app, f"speaker=owner&lang={LANG}&id=c-1", take_wav()).status == 201
    response = edit(app, "  alpha  beta gammá delta ")
    assert response.status == 200
    row = line(app, "c-1")
    assert row["text"] == "alpha beta gammá delta"  # NFC, spaces collapsed
    assert row["original_text"] == "alpha beta gamma delta"
    take1 = {"speaker": "owner", "lang": LANG, "id": "c-1", "take": 1}
    assert post_json(app, "/api/accept", take1).status == 409
    assert post_take(app, f"speaker=owner&lang={LANG}&id=c-1", take_wav()).status == 201
    assert post_json(app, "/api/accept", {**take1, "take": 2}).status == 200
    events = [(r["event"], r.get("edited"), r.get("label")) for r in labels(paths)]
    assert events == [("edit", True, None), ("accept", True, "nandi")]
    assert labels(paths)[0]["corpus_text"] == "alpha beta gamma delta"
    # Edits are for corpus lines only, and the text is checked.
    assert edit(app, "x", line_id="w-1").status == 409
    assert edit(app, "a | b").status == 400
    assert edit(app, "").status == 400


def test_edit_back_to_the_corpus_text_removes_it(app: StudioApp) -> None:
    consent(app)
    edit(app, "alpha beta")
    assert line(app, "c-1")["text"] == "alpha beta"
    edit(app, "alpha beta gamma delta")
    row = line(app, "c-1")
    assert row["text"] == "alpha beta gamma delta" and row["original_text"] is None


def test_an_edit_into_an_eval_text_is_refused(app: StudioApp, paths: StudioPaths) -> None:
    consent(app)
    path = paths.evals / "sw-kln-nandi" / "clean.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"id": "e1", "src": "x", "refs": ["Eval line here"]}) + "\n")
    assert edit(app, "eval line here.").status == 409


def test_corpus_skips_need_a_label_and_are_saved_as_labels(
    app: StudioApp, paths: StudioPaths
) -> None:
    consent(app)
    skip = {"speaker": "owner", "lang": LANG, "id": "c-2", "reason": ""}
    assert post_json(app, "/api/skip", skip).status == 400
    assert post_json(app, "/api/skip", {**skip, "label": "bogus"}).status == 400
    response = post_json(app, "/api/skip", {**skip, "label": "not_nandi", "reason": "Kipsigis"})
    assert response.status == 200
    [label] = labels(paths)
    assert label["event"] == "skip" and label["label"] == "not_nandi"
    assert label["note"] == "Kipsigis" and label["gloss_sw"] == "maana mbili"
    assert line(app, "c-2")["status"] == "skipped"
    assert "Not Nandi" in line(app, "c-2")["skip_reason"]
    # Word lines keep free-text reasons and write no label.
    word = {"speaker": "owner", "lang": LANG, "id": "w-1", "reason": "Other"}
    assert post_json(app, "/api/skip", word).status == 200
    assert len(labels(paths)) == 1


def test_add_speaker_asks_for_her_own_consent(paths: StudioPaths) -> None:
    store = Store(paths.recordings)
    answers = iter(["yes", "no"])  # 18+, then refuses TTS training
    assert add_speaker(paths, "spouse", None, ask=lambda _: next(answers)) == 1
    assert store.consent("spouse") is None and not store.has_consent("spouse")

    answers = iter(["y", "yes", "no", "yes", "no"])  # adult, train, product, credit, share
    assert add_speaker(paths, "spouse", "A Name", ask=lambda _: next(answers)) == 0
    record = store.consent("spouse")
    assert record is not None and store.has_consent("spouse")
    assert record["agreed"] == {
        "adult": True,
        "train_tts": True,
        "product_voice": False,
        "credit": True,
        "share_recordings": False,
    }
    assert record["credit_name"] == "A Name" and record["version"] == "studio-consent-v2"
    # Run again: kept, not asked.
    assert add_speaker(paths, "spouse", None, ask=lambda _: pytest.fail("asked")) == 0
    assert add_speaker(paths, "Bad Name", None, ask=lambda _: "yes") == 1


def test_takes_are_refused_without_the_speakers_consent(app: StudioApp, paths: StudioPaths) -> None:
    consent(app, "owner")
    assert post_take(app, f"speaker=spouse&lang={LANG}&id=c-1", take_wav()).status == 403


def test_report_shows_speech_minutes_toward_20_and_60(app: StudioApp, paths: StudioPaths) -> None:
    consent(app)
    post_take(app, f"speaker=owner&lang={LANG}&id=c-1", take_wav(lead=0.3, speech=2.0, tail=0.3))
    post_json(app, "/api/accept", {"speaker": "owner", "lang": LANG, "id": "c-1", "take": 1})
    [row] = totals(paths)
    assert row.accepted_seconds == pytest.approx(2.6)
    assert row.speech_seconds == pytest.approx(2.0, abs=0.1)
    assert row.corpus_lines == 1 and row.edited_lines == 0
    data = row.to_json()
    assert data["goals_minutes"] == [20, 60] and data["goal_progress"]["20"] < 0.01
    text = render([row])
    assert "goal 20 min" in text and "goal 60 min" in text and "corpus lines     1" in text
    assert bar(10, 20, width=10) == "[#####.....]  10.0 / 20 min (50%)"
    assert bar(90, 60, width=4) == "[####]  90.0 / 60 min (100%)"
    assert speech_seconds({"duration_s": 3, "warnings": ["no_speech"]}) == 0.0


def test_export_puts_corpus_sentences_in_the_manifest(app: StudioApp, paths: StudioPaths) -> None:
    consent(app)
    edit(app, "alpha beta")
    for line_id in ("c-1", "c-2"):
        post_take(app, f"speaker=owner&lang={LANG}&id={line_id}", take_wav())
        post_json(app, "/api/accept", {"speaker": "owner", "lang": LANG, "id": line_id, "take": 1})
    out = paths.recordings.parent / "export.zip"
    report = export_clips(paths, "owner", LANG, out)
    assert report.clips == [] and len(report.sentences) == 2
    with zipfile.ZipFile(out) as zf:
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["format"] == FORMAT == "tamka-studio-clips/2"
        first = manifest["sentences"][0]
        assert first["text"] == "alpha beta" and first["corpus_text"] == "alpha beta gamma delta"
        assert first["edited"] is True and first["gloss_sw"] == "maana moja"
        assert first["glotlid_niq"] == 0.9 and first["source"].startswith("usiu-")
        assert manifest["sentences"][1]["edited"] is False
        assert set(zf.namelist()) == {"manifest.json", "clips/c-1.wav", "clips/c-2.wav"}


def test_a_big_export_is_split_into_parts(app: StudioApp, paths: StudioPaths) -> None:
    consent(app)
    for line_id in ("c-1", "c-2"):
        post_take(app, f"speaker=owner&lang={LANG}&id={line_id}", take_wav())
        post_json(app, "/api/accept", {"speaker": "owner", "lang": LANG, "id": line_id, "take": 1})
    out = paths.recordings.parent / "export.zip"
    report = export_clips(paths, "owner", LANG, out, part_bytes=1000)
    assert [p.name for p in report.parts] == ["export-1.zip", "export-2.zip"]
    for n, part in enumerate(report.parts, 1):
        with zipfile.ZipFile(part) as zf:
            manifest = json.loads(zf.read("manifest.json"))
            assert manifest["part"] == {"n": n, "of": 2} and len(manifest["sentences"]) == 1
