"""Only verified, signed text is ever voiced; texts are NFC and deduplicated per language."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

from tamka_voices import DEFAULT_CONTENT
from tamka_voices.content import verified_targets


def test_only_verified_and_signed_entries(content_dir: Path) -> None:
    texts = {t.text for t in verified_targets(content_dir, ["sw", "kln-nandi"])}
    assert texts == {"Habari", "Habari yako?", "Chamgei", "Fixture ĩ?"}
    assert "Pending word" not in texts  # pending_review
    assert "Unsigned word" not in texts  # verified but no reviewed_by
    assert "Rejected text" not in texts
    assert "Thank you" not in texts  # choose_target prompt is English and needs no audio


def test_listen_type_speaks_first_accepted_answer(content_dir: Path) -> None:
    targets = verified_targets(content_dir, ["sw"])
    by_text = {t.text: t for t in targets}
    assert by_text["Habari yako?"].sources == ["sw.i2"]


def test_same_text_is_one_target_listing_every_source(content_dir: Path) -> None:
    targets = [t for t in verified_targets(content_dir, ["sw"]) if t.text == "Habari"]
    assert len(targets) == 1
    assert targets[0].sources == ["sw.habari", "sw.i1"]


def test_text_is_nfc_and_ids_are_stable(content_dir: Path) -> None:
    nandi = verified_targets(content_dir, ["kln-nandi"])
    for t in nandi:
        assert unicodedata.is_normalized("NFC", t.text)
        assert t.id.startswith("kln-nandi-")
    again = verified_targets(content_dir, ["kln-nandi"])
    assert [t.id for t in nandi] == [t.id for t in again]


def test_real_content_targets_are_all_verified_in_content() -> None:
    """Against the repo's content/: every target text is verified and signed there."""
    verified: dict[str, set[str]] = {"sw": set(), "kln-nandi": set()}
    for lang in verified:
        for line in (DEFAULT_CONTENT / "lexicon" / f"{lang}.jsonl").read_text("utf-8").splitlines():
            if line.strip():
                e = json.loads(line)
                if e["trust"] == "verified" and e.get("reviewed_by"):
                    verified[lang].add(unicodedata.normalize("NFC", e["text"]).strip())
        for unit in sorted((DEFAULT_CONTENT / lang).glob("*.json")):
            for lesson in json.loads(unit.read_text("utf-8"))["lessons"]:
                for item in lesson["items"]:
                    if item["trust"] == "verified" and item.get("reviewed_by"):
                        texts = [item["prompt"].get("text", "")]
                        texts += (item.get("answer") or {}).get("accepted", [])
                        verified[lang] |= {unicodedata.normalize("NFC", t).strip() for t in texts}
    targets = verified_targets(DEFAULT_CONTENT, ["sw", "kln-nandi"])
    assert {t.lang for t in targets} == {"sw", "kln-nandi"}
    for t in targets:
        assert t.text in verified[t.lang], t
