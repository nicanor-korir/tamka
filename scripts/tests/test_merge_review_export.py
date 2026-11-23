"""scripts/merge_review_export.py (P1): staging's review decisions merge into main safely."""

from __future__ import annotations

import ast
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import REAL_CONTENT, REPO_ROOT
from merge_review_export import ITEM_CONTENT_FIELDS, LEXEME_CONTENT_FIELDS, main, merge
from validate_content import validate

REVIEWER = "user:0b5c3a52-1111-4c4e-9a43-6c1f4d2f9e01"
KI = Path("lexicon/ki.jsonl")
SW_U02 = Path("sw/unit-02-market.json")


@pytest.fixture
def trees(tmp_path: Path) -> tuple[Path, Path, Path]:
    """base (what staging loaded), exported (base + staging's decisions), ours (main)."""
    out = []
    for name in ("base", "exported", "ours"):
        root = tmp_path / name
        shutil.copytree(REAL_CONTENT, root, ignore=shutil.ignore_patterns("package.json"))
        out.append(root)
    return out[0], out[1], out[2]


def lexicon(root: Path, rel: Path = KI) -> list[dict[str, Any]]:
    lines = (root / rel).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line]


def edit_lexeme(root: Path, lexeme_id: str, fn: Callable[[dict[str, Any]], None]) -> None:
    for path in (root / "lexicon").glob("*.jsonl"):
        lines = path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if line and json.loads(line)["id"] == lexeme_id:
                entry = json.loads(line)
                fn(entry)
                lines[i] = json.dumps(entry, ensure_ascii=False)
                path.write_text("\n".join(lines) + "\n", encoding="utf-8")
                return
    raise KeyError(lexeme_id)


def append_lexeme(root: Path, entry: dict[str, Any]) -> None:
    path = root / "lexicon" / f"{entry['lang']}.jsonl"
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def edit_item(root: Path, item_id: str, fn: Callable[[dict[str, Any]], None]) -> None:
    for path in root.glob("*/unit-*.json"):
        unit = json.loads(path.read_text(encoding="utf-8"))
        for lesson in unit["lessons"]:
            for entry in lesson["items"]:
                if entry["id"] == item_id:
                    fn(entry)
                    path.write_text(
                        json.dumps(unit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                    )
                    return
    raise KeyError(item_id)


def item(root: Path, item_id: str) -> dict[str, Any]:
    for path in root.glob("*/unit-*.json"):
        for lesson in json.loads(path.read_text(encoding="utf-8"))["lessons"]:
            for entry in lesson["items"]:
                if entry["id"] == item_id:
                    found: dict[str, Any] = entry
                    return found
    raise KeyError(item_id)


def pending_lexeme(root: Path) -> str:
    return next(e["id"] for e in lexicon(root) if e["trust"] == "pending_review")


def pending_item(root: Path) -> str:
    unit = json.loads((root / SW_U02).read_text(encoding="utf-8"))
    return next(
        e["id"] for ls in unit["lessons"] for e in ls["items"] if e["trust"] == "pending_review"
    )


def verify(entry: dict[str, Any]) -> None:
    entry["trust"] = "verified"
    entry["reviewed_by"] = [REVIEWER]


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*.json*"))}


def test_content_fields_match_the_loader() -> None:
    tree = ast.parse((REPO_ROOT / "apps/api/tamka/content/load.py").read_text(encoding="utf-8"))
    consts = {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id in ("ITEM_CONTENT_FIELDS", "LEXEME_CONTENT_FIELDS")
    }
    assert consts == {
        "ITEM_CONTENT_FIELDS": ITEM_CONTENT_FIELDS,
        "LEXEME_CONTENT_FIELDS": LEXEME_CONTENT_FIELDS,
    }


def test_nothing_exported_changes_nothing(trees: tuple[Path, Path, Path]) -> None:
    base, exported, ours = trees
    before = snapshot(ours)
    report = merge(base, exported, ours, write=True)
    assert (report.applied, report.added, report.skipped, report.files) == ([], [], [], [])
    assert snapshot(ours) == before


def test_a_decision_lands_and_other_lines_keep_their_bytes(
    trees: tuple[Path, Path, Path],
) -> None:
    base, exported, ours = trees
    word = pending_lexeme(base)
    edit_lexeme(exported, word, verify)
    before = snapshot(ours)

    report = merge(base, exported, ours, write=True)

    assert report.applied == [word] and report.files == [str(KI)]
    entry = next(e for e in lexicon(ours) if e["id"] == word)
    assert entry["trust"] == "verified" and entry["reviewed_by"] == [REVIEWER]
    after = snapshot(ours)
    assert {k for k in after if after[k] != before[k]} == {str(KI)}
    old = before[str(KI)].decode().splitlines()
    new = after[str(KI)].decode().splitlines()
    assert [i for i, (a, b) in enumerate(zip(old, new, strict=True)) if a != b] == [
        next(i for i, line in enumerate(old) if f'"{word}"' in line)
    ]
    assert validate(ours).errors == []


def test_dry_run_writes_nothing(trees: tuple[Path, Path, Path]) -> None:
    base, exported, ours = trees
    edit_lexeme(exported, pending_lexeme(base), verify)
    before = snapshot(ours)
    assert main(["--base", str(base), "--exported", str(exported), str(ours), "--dry-run"]) == 0
    assert snapshot(ours) == before


def test_work_committed_on_main_since_the_deploy_is_kept(
    trees: tuple[Path, Path, Path],
) -> None:
    base, exported, ours = trees
    word = pending_lexeme(base)
    edit_lexeme(exported, word, verify)
    # On main since the deploy: a new word, and a note on the same lexeme.
    new_word = {**lexicon(base)[0], "id": "ki.p1_new_on_main", "text": "Nĩ main"}
    append_lexeme(ours, new_word)
    edit_lexeme(ours, word, lambda e: e.__setitem__("notes", "edited on main"))

    report = merge(base, exported, ours, write=True)

    assert report.applied == [word]
    rows = {e["id"]: e for e in lexicon(ours)}
    assert rows["ki.p1_new_on_main"]["text"] == "Nĩ main"
    assert rows[word]["notes"] == "edited on main" and rows[word]["trust"] == "verified"


def test_text_changed_on_main_skips_the_decision(trees: tuple[Path, Path, Path]) -> None:
    base, exported, ours = trees
    word = pending_lexeme(base)
    edit_lexeme(exported, word, verify)
    edit_lexeme(ours, word, lambda e: e.__setitem__("gloss_en", "a better gloss"))
    before = snapshot(ours)

    report = merge(base, exported, ours, write=True)

    assert report.applied == [] and [i for i, _ in report.skipped] == [word]
    assert "text changed on main" in report.skipped[0][1]
    assert snapshot(ours) == before


def test_both_sides_changing_trust_is_a_conflict(trees: tuple[Path, Path, Path]) -> None:
    base, exported, ours = trees
    word = pending_lexeme(base)
    edit_lexeme(exported, word, verify)
    edit_lexeme(ours, word, lambda e: e.__setitem__("trust", "rejected"))
    report = merge(base, exported, ours, write=True)
    assert report.applied == [] and report.skipped == [
        (word, "`trust` changed both on main and on staging")
    ]


def test_suggested_word_is_appended_once(trees: tuple[Path, Path, Path]) -> None:
    base, exported, ours = trees
    suggested = {
        "id": "ki.p1_suggested",
        "lang": "ki",
        "text": "Ũhoro",
        "gloss_en": "news",
        "sources": ["contributor"],
        "trust": "pending_review",
    }
    append_lexeme(exported, suggested)

    report = merge(base, exported, ours, write=True)
    assert report.added == ["ki.p1_suggested"]
    assert lexicon(ours)[-1] == suggested
    assert validate(ours).errors == []

    again = merge(base, exported, ours, write=True)  # main now has it: nothing to do
    assert (again.added, again.skipped, again.files) == ([], [], [])


def test_suggested_id_already_on_main_with_other_text_is_skipped(
    trees: tuple[Path, Path, Path],
) -> None:
    base, exported, ours = trees
    word = {
        "id": "ki.p1_clash",
        "lang": "ki",
        "text": "A",
        "gloss_en": "a",
        "trust": "pending_review",
    }
    append_lexeme(exported, word)
    append_lexeme(ours, {**word, "text": "B"})
    report = merge(base, exported, ours, write=True)
    assert report.added == [] and [i for i, _ in report.skipped] == ["ki.p1_clash"]


def test_email_addresses_never_reach_git(trees: tuple[Path, Path, Path]) -> None:
    base, exported, ours = trees
    word = pending_lexeme(base)
    edit_lexeme(exported, word, lambda e: e.__setitem__("notes", "ask jane.doe@example.com"))
    append_lexeme(
        exported,
        {
            "id": "ki.p1_pii",
            "lang": "ki",
            "text": "X",
            "gloss_en": "x",
            "notes": "from someone@example.org",
            "trust": "pending_review",
        },
    )
    before = snapshot(ours)
    report = merge(base, exported, ours, write=True)
    assert sorted(i for i, _ in report.skipped) == sorted([word, "ki.p1_pii"])
    assert all("email" in why for _, why in report.skipped)
    assert snapshot(ours) == before


def test_item_correction_merges_with_a_main_only_field(trees: tuple[Path, Path, Path]) -> None:
    base, exported, ours = trees
    item_id = pending_item(base)

    def correct(entry: dict[str, Any]) -> None:
        verify(entry)
        entry["reviewed_revision"] = 2
        entry["explanation"] = "Corrected by a reviewer."

    edit_item(exported, item_id, correct)
    edit_item(ours, item_id, lambda e: e.__setitem__("notes", "main-only note"))

    report = merge(base, exported, ours, write=True)

    assert report.applied == [item_id] and report.files == [str(SW_U02)]
    merged = item(ours, item_id)
    assert merged["explanation"] == "Corrected by a reviewer."
    assert merged["trust"] == "verified" and merged["reviewed_revision"] == 2
    assert merged["notes"] == "main-only note"
    assert validate(ours).errors == []


def test_rejection_removes_a_stale_signature(trees: tuple[Path, Path, Path]) -> None:
    base, exported, ours = trees
    item_id = pending_item(base)
    for root in trees:
        edit_item(root, item_id, verify)

    def reject(entry: dict[str, Any]) -> None:
        entry["trust"] = "rejected"
        del entry["reviewed_by"]

    edit_item(exported, item_id, reject)
    report = merge(base, exported, ours, write=True)
    assert report.applied == [item_id]
    merged = item(ours, item_id)
    assert merged["trust"] == "rejected" and "reviewed_by" not in merged


def test_entry_deleted_on_main_is_skipped(trees: tuple[Path, Path, Path]) -> None:
    base, exported, ours = trees
    word = pending_lexeme(base)
    edit_lexeme(exported, word, verify)
    path = ours / KI
    kept = [
        line for line in path.read_text(encoding="utf-8").splitlines() if f'"{word}"' not in line
    ]
    path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    report = merge(base, exported, ours, write=True)
    assert report.skipped == [(word, "not on main any more")]


def test_not_a_content_dir_fails(tmp_path: Path) -> None:
    assert main(["--base", str(tmp_path), "--exported", str(tmp_path), str(tmp_path)]) == 1
