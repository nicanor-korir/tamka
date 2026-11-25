"""R-11: `studio export-clips` zips a speaker's word takes as native clips for /admin/audio.

Fake WAVs (tones) and fixture script lines and lexicon rows with placeholder text only ("Word one",
"A placeholder sentence here"): no Kenyan-language text is written here.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from tamka_voices.studio import StudioPaths
from tamka_voices.studio.__main__ import main
from tamka_voices.studio.export_clips import FORMAT, ExportError, export_clips
from tamka_voices.studio.qc import analyse
from tamka_voices.studio.scripts import ScriptLine
from tamka_voices.studio.store import Store
from tamka_voices.studio.wavcheck import parse_wav
from tests.studio_helpers import RATE, make_paths, take_wav

LANG = "kln-nandi"
SPEAKER = "owner"
SCRIPT = (
    "id\ttext\tgloss_en\tsource\n"
    "w-1\tWord one\tfixture\tkln-nandi.word_one,owner\n"  # by its own reference
    "w-2\tWord two\tfixture\towner\n"  # by exact text
    "w-3\tA placeholder sentence here\tfixture\tkln-nandi.s.owner_0001,owner\n"  # a sentence
    "w-4\tWord four\tfixture\tkln-nandi.word_four,hollis1909,pending\n"  # spelt otherwise
    "w-5\tTwin\tfixture\towner\n"  # matches two lexemes
    "w-6\tWord six\tfixture\tkln-nandi.word_six,owner\n"  # skipped in the studio
    "w-7\tWord seven\tfixture\tkln-nandi.word_seven,owner\n"  # a take, not accepted yet
    "w-8\tWord eight\tfixture\tkln-nandi.word_eight,owner\n"  # clipped take
)
LEXICON = [
    {"id": "kln-nandi.word_one", "text": "Word one", "trust": "verified"},
    {"id": "kln-nandi.word_two", "text": "Word two", "trust": "pending_review"},
    {"id": "kln-nandi.word_four", "text": "Word fore", "trust": "pending_review"},
    {"id": "kln-nandi.twin_a", "text": "Twin", "trust": "pending_review"},
    {"id": "kln-nandi.twin_b", "text": "Twin", "trust": "pending_review"},
    {"id": "kln-nandi.word_six", "text": "Word six", "trust": "pending_review"},
    {"id": "kln-nandi.word_seven", "text": "Word seven", "trust": "pending_review"},
    {"id": "kln-nandi.word_eight", "text": "Word eight", "trust": "pending_review"},
]


def studio(tmp_path: Path) -> tuple[StudioPaths, Store]:
    paths = make_paths(tmp_path, {LANG: SCRIPT})
    paths = StudioPaths(
        scripts=paths.scripts,
        recordings=paths.recordings,
        static=paths.static,
        evals=paths.evals,
        lexicon=tmp_path / "lexicon",
    )
    paths.lexicon.mkdir()
    (paths.lexicon / f"{LANG}.jsonl").write_text(
        "".join(json.dumps({**row, "lang": LANG}) + "\n" for row in LEXICON), "utf-8"
    )
    store = Store(paths.recordings)
    store.save_consent(SPEAKER, {"adult": True, "train_tts": True})
    return paths, store


def line(line_id: str, text: str) -> ScriptLine:
    return ScriptLine(id=line_id, lang=LANG, text=text, gloss_en="", source="", file="t.tsv")


def record(store: Store, line_id: str, text: str, wav: bytes, accept: bool = True) -> Any:
    pcm_line = line(line_id, text)
    pcm = parse_wav(wav)
    qc = analyse(pcm.samples, pcm.rate, text)
    rec = store.add_take(SPEAKER, pcm_line, wav, RATE, qc, "test mic")
    if accept:
        store.accept(SPEAKER, pcm_line, rec["take"])
    return rec


def test_export_maps_words_and_lists_what_it_skips(tmp_path: Path) -> None:
    paths, store = studio(tmp_path)
    one, two = take_wav(speech=0.8), take_wav(speech=0.9)
    record(store, "w-1", "Word one", one)
    record(store, "w-2", "Word two", two)
    record(store, "w-3", "A placeholder sentence here", take_wav())
    record(store, "w-4", "Word four", take_wav())
    record(store, "w-5", "Twin", take_wav())
    record(store, "w-6", "Word six", take_wav())
    store.skip(SPEAKER, line("w-6", "Word six"), "The text looks wrong")
    seven = take_wav(speech=0.7)
    record(store, "w-7", "Word seven", seven, accept=False)
    record(store, "w-8", "Word eight", take_wav(amp=1.2))  # clipped

    out = tmp_path / "clips.zip"
    report = export_clips(paths, SPEAKER, LANG, out)
    assert [(c["line_id"], c["lexeme_id"]) for c in report.clips] == [
        ("w-1", "kln-nandi.word_one"),
        ("w-2", "kln-nandi.word_two"),
        ("w-7", "kln-nandi.word_seven"),  # the newest take on disk when none is accepted
    ]
    reasons = {s["line_id"]: s["reason"] for s in report.skipped}
    assert reasons["w-3"].startswith("not a single word")
    assert "writes kln-nandi.word_four as 'Word fore'" in reasons["w-4"]
    assert reasons["w-5"].startswith("the text matches 2 words")
    assert reasons["w-6"].startswith("skipped in the studio")
    assert "clipping" in reasons["w-8"]
    assert set(reasons) == {"w-3", "w-4", "w-5", "w-6", "w-8"}

    with zipfile.ZipFile(out) as zf:
        assert sorted(zf.namelist()) == [
            "clips/w-1.wav", "clips/w-2.wav", "clips/w-7.wav", "manifest.json",
        ]  # fmt: skip
        manifest = json.loads(zf.read("manifest.json"))
        assert zf.read("clips/w-1.wav") == one and zf.read("clips/w-7.wav") == seven
    assert (manifest["format"], manifest["speaker"], manifest["lang"]) == (FORMAT, SPEAKER, LANG)
    assert manifest["consent"]["agreed"]["train_tts"] is True
    first = manifest["clips"][0]
    assert first["sha256"] == hashlib.sha256(one).hexdigest() and first["text"] == "Word one"
    assert first["take_file"] == "w-1.wav" and first["file"] == "clips/w-1.wav"
    assert manifest["clips"][2]["take_file"] == "w-7.take1.wav"
    assert len(manifest["skipped"]) == 5
    text = report.render()
    assert "3 word clips" in text and "5 lines skipped" in text and str(out) in text


def test_dry_run_writes_nothing_and_default_zip_stays_in_the_ignored_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    paths, store = studio(tmp_path)
    record(store, "w-1", "Word one", take_wav())
    assert main(["export-clips", "--speaker", SPEAKER, "--lang", LANG, "--dry-run"], paths) == 0
    assert "1 word clips" in capsys.readouterr().out
    assert not list(tmp_path.rglob("*.zip"))
    report = export_clips(paths, SPEAKER, LANG, None)
    assert report.out is not None and report.out.is_relative_to(paths.recordings)


def test_no_consent_or_no_recordings_is_refused(tmp_path: Path) -> None:
    paths, store = studio(tmp_path)
    with pytest.raises(ExportError, match="no recordings"):
        export_clips(paths, SPEAKER, LANG, None)
    record(store, "w-1", "Word one", take_wav())
    (paths.recordings / SPEAKER / "consent.json").unlink()
    with pytest.raises(ExportError, match="no studio consent"):
        export_clips(paths, SPEAKER, LANG, None)
    with pytest.raises(ExportError):
        export_clips(paths, "Bad Name", LANG, None)
