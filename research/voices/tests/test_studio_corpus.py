"""R-13: `studio build-corpus-script` (USIU corpus → 30-corpus-candidates.tsv).

The fake corpus holds placeholder words ("alpha beta gamma delta"), never Kenyan-language text.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import pytest

from tamka_voices import DEFAULT_LOCK, REPO_ROOT
from tamka_voices.lock import load_lock
from tamka_voices.studio import StudioPaths, corpus
from tamka_voices.studio.scripts import load_script
from tests.studio_helpers import make_paths

ROWS = [
    ("alpha beta gamma delta", "maana moja"),  # kept
    ("Alpha beta, gamma delta!", "maana mbili"),  # a normalised duplicate of the first
    ("alpha beta gamma delta", "maana tatu"),  # an exact duplicate (a third meaning: dropped)
    ("one two three", "fupi"),  # 3 words: too short
    ("one two three .", "fupi"),  # "." isn't a word: still 3
    ("w " * 16, "ndefu"),  # 16 words: too long
    ("epsilon zeta eta theta 12", "namba"),  # digits
    ("iota kappa lambda mu", "eval ref"),  # a reference of the eval set
    ("nu xi omicron pi", "Eval source text"),  # its Kiswahili side is an eval source
    ("rho sigma tau upsilon", "content"),  # in content/
    ("phi chi psi omega", "script"),  # in another studio script
    ("nandi like line here", "maana nne"),  # kept, ranked first
    ("other dialect line here", "maana tano"),  # kept, ranked second
]


def fake_zip(rows: list[tuple[str, str]] = ROWS, bad_utf8: bool = True) -> bytes:
    csv_body = "Kalenjin,Kiswahili\n" + "".join(f'"{k}","{s}"\n' for k, s in rows)
    data = csv_body.encode()
    if bad_utf8:
        data += b'"\xff\xfe broken","x"\n'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"waleghwa-low-resource-language-data-x/{corpus.CSV_NAME}", data)
    return buf.getvalue()


class FakeLid:
    def top(self, text: str, k: int) -> list[tuple[str, float]]:
        if text.startswith("nandi"):
            return [(corpus.NANDI_LABEL, 0.9), (corpus.KIPSIGIS_LABEL, 0.1)]
        if text.startswith("other"):
            return [(corpus.KIPSIGIS_LABEL, 0.7), (corpus.NANDI_LABEL, 0.3)]
        return [(corpus.KIPSIGIS_LABEL, 0.5), (corpus.NANDI_LABEL, 0.4)]


@pytest.fixture
def setup(tmp_path: Path) -> tuple[StudioPaths, Path]:
    paths = make_paths(
        tmp_path, {"kln-nandi": "id\ttext\tgloss_en\tsource\nx-1\tphi chi psi omega\t\towner\n"}
    )
    sets = paths.evals / "sw-kln"
    sets.mkdir(parents=True)
    rows = [
        {"id": "e1", "src": "Some source", "refs": ["Iota kappa lambda mu."]},
        {"id": "e2", "src": "Eval source text.", "refs": ["unrelated words in here"]},
    ]
    (sets / "public-heldout.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    content = tmp_path / "content"
    (content / "lexicon").mkdir(parents=True)
    (content / "lexicon" / "kln-nandi.jsonl").write_text(
        json.dumps({"id": "kln-nandi.x", "text": "rho sigma tau upsilon"}) + "\n", "utf-8"
    )
    return paths, content


def build(setup: tuple[StudioPaths, Path], lid: Any = None, **kw: Any) -> corpus.BuildReport:
    paths, content = setup
    data = fake_zip()
    return corpus.build(
        paths,
        "kln-nandi",
        data,
        lid,
        content_dir=content,
        eval_roots=(paths.evals,),
        zip_sha256=hashlib.sha256(data).hexdigest(),
        tool=None,
        **kw,
    )


def test_pins_match_the_held_out_builder() -> None:
    source = (REPO_ROOT / "ml/tamka_ml/evals/build_public_heldout.py").read_text("utf-8")
    assert re.search(rf'ZIP_SHA256 = "{corpus.ZIP_SHA256}"', source)
    assert re.search(rf'CSV_NAME = "{re.escape(corpus.CSV_NAME)}"', source)
    pin = load_lock(DEFAULT_LOCK).text_tool("glotlid")
    assert pin.repo_id == "cis-lmu/glotlid" and pin.licence == "Apache-2.0"
    assert len(pin.revision) == 40 and len(pin.sha256) == 64


def test_filters_dedups_and_excludes_eval_content_and_scripts(
    setup: tuple[StudioPaths, Path],
) -> None:
    report = build(setup, FakeLid())
    assert report.not_utf8 == 1
    assert report.out_of_range == 3 and report.with_digits == 1
    assert report.duplicates == 2 and report.in_eval_sets == 2
    assert report.in_content_or_scripts == 2
    assert report.candidates == 3 and report.written == 3
    assert report.likely_nandi_all == 1

    paths, _ = setup
    script = load_script(paths.scripts, "kln-nandi", {})
    lines = [line for line in script.lines if line.file == corpus.FILE_NAME]
    assert [line.text for line in lines] == [
        "nandi like line here",  # P(Nandi) 0.9
        "alpha beta gamma delta",  # 0.4
        "other dialect line here",  # 0.3
    ]
    first = lines[0]
    assert first.corpus and first.score == pytest.approx(0.9) and first.gloss_sw == "maana nne"
    alpha = next(line for line in lines if line.text.startswith("alpha"))
    assert alpha.gloss_sw == "maana moja / maana mbili"
    assert alpha.id == "kln-nandi-usiu-" + hashlib.sha256(alpha.text.encode()).hexdigest()[:10]
    assert alpha.source == corpus.SOURCE_COLUMN
    assert not script.problems


def test_cap_and_unranked_fallback(setup: tuple[StudioPaths, Path]) -> None:
    report = build(setup, None, cap=2, ranking_note="no model")
    assert not report.ranked and report.written == 2
    paths, _ = setup
    text = (paths.scripts / "kln-nandi" / corpus.FILE_NAME).read_text("utf-8")
    assert "UNRANKED (corpus order): no model" in text
    lines = load_script(paths.scripts, "kln-nandi", {}).lines
    corpus_lines = [line for line in lines if line.corpus]
    assert [line.text for line in corpus_lines] == [
        "alpha beta gamma delta",
        "nandi like line here",
    ]
    assert all(line.score is None for line in corpus_lines)


def test_main_falls_back_to_unranked_when_glotlid_is_missing(
    setup: tuple[StudioPaths, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths, content = setup
    data = fake_zip()
    zip_path = tmp_path / "corpus.zip"
    zip_path.write_bytes(data)
    monkeypatch.setattr(corpus, "ZIP_SHA256", hashlib.sha256(data).hexdigest())

    def no_model(pin: Any, cache: Path) -> Any:
        raise ImportError("No module named 'fasttext'")

    code = corpus.main(
        ["--lang", "kln-nandi", "--zip", str(zip_path), "--content", str(content)],
        paths,
        lid_loader=no_model,
    )
    assert code == 0
    text = (paths.scripts / "kln-nandi" / corpus.FILE_NAME).read_text("utf-8")
    assert "UNRANKED" in text and "fasttext" in text


def test_download_checks_hash_and_budget(tmp_path: Path) -> None:
    body = b"zip bytes"

    def opener(url: str, timeout: float) -> Any:
        return io.BytesIO(body)

    good = hashlib.sha256(body).hexdigest()
    dest = tmp_path / "c" / "x.zip"
    assert corpus.download("u", good, dest, opener=opener).read_bytes() == body
    with pytest.raises(corpus.CorpusError, match="not the pinned"):
        corpus.download("u", "0" * 64, tmp_path / "y.zip", opener=opener)
    assert not (tmp_path / "y.zip").exists() and not (tmp_path / "y.zip.part").exists()

    ticks = iter([0.0, 1000.0, 1000.0])
    with pytest.raises(corpus.CorpusError, match="not downloaded within"):
        corpus.download(
            "u", good, tmp_path / "z.zip", opener=opener, budget_s=5, clock=lambda: next(ticks)
        )

    def offline(url: str, timeout: float) -> Any:
        raise OSError("network down")

    with pytest.raises(corpus.CorpusError, match="download failed"):
        corpus.download("u", good, tmp_path / "w.zip", opener=offline)


def test_committed_script_is_corpus_text_only() -> None:
    """The committed TSV: the header, the cap, and every line from the corpus file format."""
    path = REPO_ROOT / "research/voices/studio/scripts/kln-nandi" / corpus.FILE_NAME
    script = load_script(path.parent.parent, "kln-nandi", {})
    lines = [line for line in script.lines if line.file == corpus.FILE_NAME]
    assert 0 < len(lines) <= corpus.CAP
    assert all(line.corpus and line.source == corpus.SOURCE_COLUMN for line in lines)
    assert all(
        corpus.MIN_WORDS <= corpus.word_count(line.text) <= corpus.MAX_WORDS for line in lines
    )
    assert (path.parent / "NOTICE-USIU-corpus.md").is_file()
