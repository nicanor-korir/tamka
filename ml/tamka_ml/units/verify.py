"""The owner verification file (P4, owner 2026-11-24; docs/07 → Owner verification file).

`content/verify/<lang>-words.yaml` lists words the owner checks by hand, outside the reviewer
desk: the pending Nandi words from Hollis (1909). Per word the owner writes `verified: yes | no |
reject` and optionally `fix_text` / `fix_gloss` (a correction, applied before verifying). Each
word's unit topic stays in `content/topics/<lang>.yaml` (the file shows it as a comment).

`python -m tamka_ml.units verify --lang <lang>` applies it to `content/lexicon/<lang>.jsonl`:

- **yes**: the word becomes `verified`, signed `reviewed_by: ["owner"]` (the owner is the
  language's lead: one lead approval verifies a word, docs/07 → Review workflow), with a
  `verification` record (decision, by, role, via, date; `corrected_from` for a correction). A
  correction is a new revision, so the signature carries `reviewed_revision` = the next revision
  (docs/07 → Loading: Signatures).
- **reject**: the word becomes `rejected` (never taught).
- **no** or blank: nothing changes. `no` never undoes an earlier decision (the loader never lets
  an unsigned status downgrade one): use the reviewer desk for that.
- **Precedence (R-10).** The file decides words that are still pending, and may change its own
  earlier decisions. It never overturns a decision made elsewhere: `reject` on a word already
  verified in /reviewer (or signed in content/), or `yes` on a word a reviewer rejected, is
  skipped with a message (the nightly export brings app decisions into the lexicon). The content
  loader applies the same rule on the database side, for app decisions the export hasn't brought
  in yet (`tamka.content.load`, `kept_in_app`). docs/07 → Owner verification file → Precedence.

The deploy's content load then applies the signed `verified` (or `rejected`) to the database, and
the nightly export writes the same values back, so nothing is reverted. Idempotent: a second run
changes nothing. Words not in the file are never touched; no Kenyan-language text is written
except the owner's own corrections (NFC).

It also writes the studio script `research/voices/studio/scripts/<lang>/20-verify-words.tsv`: one
line per word of the file that isn't rejected, with its current text, so verified words (and
pending ones, marked as such) can be recorded.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from tamka.text import nfc
from tamka_ml.units.outline import Config, OutlineError

DECISIONS = {"yes": "yes", "no": "no", "reject": "reject", "rejected": "reject"}
OWNER_TAG = "owner"  # reviewed_by tag of the owner's signature (as on the owner's seed words)
STUDIO_FILE = "20-verify-words.tsv"
STUDIO_HEADER = ("id", "text", "gloss_en", "source")
# Precedence (R-10): the file never overturns a decision made in /reviewer.
OVERTURN_VERIFIED = (
    "already verified in /reviewer (or signed in content/), and the file doesn't overturn that; "
    "to change it, correct it in /reviewer or withdraw it with python -m tamka.trust.revoke"
)
OVERTURN_REJECTED = "rejected in /reviewer, and the file doesn't overturn a reviewer's decision"


@dataclass(frozen=True)
class VerifyEntry:
    id: str
    text: str  # the word as it was when the file was made (read-only for the owner)
    gloss: str
    decision: str  # "yes" | "no" | "reject"
    fix_text: str | None = None
    fix_gloss: str | None = None


@dataclass
class VerifyReport:
    verified: list[str] = field(default_factory=list)
    corrected: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    unchanged: int = 0
    open: int = 0  # `no` or blank
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (id, why): nothing applied
    notes: list[str] = field(default_factory=list)

    @property
    def changed(self) -> int:
        return len(self.verified) + len(self.rejected)

    def summary(self) -> str:
        return (
            f"{len(self.verified)} verified ({len(self.corrected)} corrected), "
            f"{len(self.rejected)} rejected, {self.unchanged} already done, {self.open} not "
            f"checked yet, {len(self.skipped)} skipped"
        )


def verify_path(config: Config, content: Path, lang: str) -> Path:
    """`<content>/<verify_dir>/<lang>-words.yaml`."""
    return content / str(config.raw.get("verify_dir", "verify")) / f"{lang}-words.yaml"


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = " ".join(nfc(str(value)).split())
    return text or None


def read_verify(config: Config, content: Path, lang: str) -> list[VerifyEntry]:
    """The file's entries in file order ([] when there is no file). Structural problems (bad
    YAML, an unknown decision, a duplicate id, a `topic` key) raise OutlineError."""
    path = verify_path(config, content, lang)
    if not path.is_file():
        return []
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise OutlineError(f"{path}: not valid YAML ({exc})") from exc
    if not isinstance(data, dict) or not isinstance(data.get("words") or [], list):
        raise OutlineError(f"{path}: expected `lang:` and a `words:` list")
    if data.get("lang") != lang:
        raise OutlineError(f"{path}: lang is {data.get('lang')!r}, not {lang!r}")
    out: list[VerifyEntry] = []
    seen: set[str] = set()
    bad: list[str] = []
    for n, raw in enumerate(data.get("words") or [], 1):
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
            bad.append(f"word {n}: needs an `id`")
            continue
        wid = raw["id"]
        if wid in seen:
            bad.append(f"{wid}: listed twice")
            continue
        seen.add(wid)
        value = raw.get("verified")
        if value is None or value is False:
            decision = "no"
        elif value is True:
            decision = "yes"
        else:
            key = str(value).strip().lower()
            if key not in DECISIONS:
                bad.append(f"{wid}: verified is {value!r}; write yes, no or reject")
                continue
            decision = DECISIONS[key]
        if "topic" in raw:
            bad.append(f"{wid}: change its topic in content/topics/{lang}.yaml, not here")
            continue
        out.append(
            VerifyEntry(
                id=wid,
                text=_text(raw.get("text")) or "",
                gloss=_text(raw.get("gloss")) or "",
                decision=decision,
                fix_text=_text(raw.get("fix_text")),
                fix_gloss=_text(raw.get("fix_gloss")),
            )
        )
    if bad:
        raise OutlineError(f"{path}: " + "; ".join(bad))
    return out


# ───────────── apply ─────────────


def used_by_items(units: list[dict[str, Any]]) -> set[str]:
    """Every word an item lists, or offers as a distractor (any trust)."""
    out: set[str] = set()
    for unit in units:
        for lesson in unit.get("lessons", []):
            for item in lesson.get("items", []):
                out.update(item.get("lexemes", []))
                prov = item.get("provenance")
                if isinstance(prov, dict):
                    out.update(prov.get("distractor_ids") or [])
    return out


def decided_by_file(row: dict[str, Any], prior: dict[str, Any], via: str) -> bool:
    """The word's current decision is this file's own (so the file may change its mind): the
    `verification` stamp is the owner's from `via`, says the same as `trust`, and a verified word
    still carries only the owner's signature (not a reviewer's from the app, via the export)."""
    if prior.get("via") != via or prior.get("by") != OWNER_TAG:
        return False
    if row.get("trust") == "rejected":
        return prior.get("decision") == "rejected"
    if row.get("trust") == "verified":
        return prior.get("decision") == "verified" and row.get("reviewed_by") == [OWNER_TAG]
    return False


def apply_entries(
    entries: list[VerifyEntry],
    rows: list[dict[str, Any]],
    *,
    lang: str,
    used: set[str],
    date: str,
    via: str,
) -> VerifyReport:
    """Apply the owner's decisions to the lexicon rows (in place). Per-word problems are reported
    in `skipped` (that word is left as it is); an id that isn't in the lexicon raises."""
    by_id = {r["id"]: r for r in rows}
    missing = [e.id for e in entries if e.id not in by_id]
    if missing:
        raise OutlineError(f"not in content/lexicon/{lang}.jsonl: {', '.join(missing)}")
    report = VerifyReport()
    for e in entries:
        row = by_id[e.id]
        if row.get("lang") != lang:
            raise OutlineError(f"{e.id}: lang {row.get('lang')!r}, not {lang!r}")
        found = row.get("verification")
        prior: dict[str, Any] = found if isinstance(found, dict) else {}
        if e.decision == "no":
            report.open += 1
            if prior.get("by") == OWNER_TAG and row.get("trust") in ("verified", "rejected"):
                report.notes.append(
                    f"{e.id} was {row['trust']} from this file earlier; `no` doesn't undo that "
                    "(use /reviewer)"
                )
            continue
        new_text = e.fix_text or row["text"]
        new_gloss = e.fix_gloss or row["gloss_en"]
        if e.text != row["text"] and e.fix_text != row["text"]:
            why = f"the lexicon says text {row['text']!r}, the file {e.text!r}"
            report.skipped.append((e.id, f"{why}: write a change in fix_text, not text"))
            continue
        if e.gloss != row["gloss_en"] and e.fix_gloss != row["gloss_en"]:
            why = f"the lexicon says gloss {row['gloss_en']!r}, the file {e.gloss!r}"
            report.skipped.append((e.id, f"{why}: write a change in fix_gloss, not gloss"))
            continue
        stamp = {"by": OWNER_TAG, "role": f"{lang} lead", "via": via, "date": date}
        mine = decided_by_file(row, prior, via)
        if e.decision == "reject":
            if e.fix_text or e.fix_gloss:
                report.notes.append(f"{e.id}: rejected, so its fix_text / fix_gloss are ignored")
            if row.get("trust") == "rejected":
                report.unchanged += 1
                continue
            if row.get("trust") == "verified" and not mine:
                report.skipped.append((e.id, OVERTURN_VERIFIED))
                continue
            row["trust"] = "rejected"
            row.pop("reviewed_by", None)
            row.pop("reviewed_revision", None)
            row["verification"] = {"decision": "rejected", **stamp}
            report.rejected.append(e.id)
            continue
        changed = new_text != row["text"] or new_gloss != row["gloss_en"]
        if row.get("trust") == "rejected" and not mine:
            report.skipped.append((e.id, OVERTURN_REJECTED))
            continue
        if not changed and row.get("trust") == "verified" and row.get("reviewed_by"):
            report.unchanged += 1
            continue
        if changed and e.id in used:
            why = "lesson items already use this word: correct it in /reviewer"
            report.skipped.append((e.id, f"{why}, which sends those items back for review"))
            continue
        verification: dict[str, Any] = {"decision": "verified", **stamp}
        if changed:
            was = {}
            if new_text != row["text"]:
                was["text"] = row["text"]
            if new_gloss != row["gloss_en"]:
                was["gloss_en"] = row["gloss_en"]
            verification["corrected_from"] = was
            # A content change is a new revision in the database; sign that one.
            revision = int(row.get("reviewed_revision", 1)) + 1
            row["text"], row["gloss_en"] = new_text, new_gloss
            report.corrected.append(e.id)
        else:
            revision = 1
        row["trust"] = "verified"
        row["reviewed_by"] = [OWNER_TAG]
        if revision == 1:
            row.pop("reviewed_revision", None)
        else:
            row["reviewed_revision"] = revision
        row["verification"] = verification
        report.verified.append(e.id)
    return report


def write_lexicon(path: Path, rows: list[dict[str, Any]], changed: set[str]) -> None:
    """Rewrite only the lines of `changed` ids (one JSON object per line); every other line keeps
    its bytes."""
    lines = path.read_text(encoding="utf-8").splitlines()
    by_id = {r["id"]: r for r in rows}
    out: list[str] = []
    for line in lines:
        if line.strip():
            wid = json.loads(line)["id"]
            if wid in changed:
                line = json.dumps(by_id[wid], ensure_ascii=False)
        out.append(line)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


# ───────────── studio script ─────────────


def studio_line_id(lang: str, text: str) -> str:
    """The studio's line id for a text (`tamka_voices.content.TextTarget.id`): recordings stay
    tied to the text, whichever script file lists it."""
    digest = hashlib.sha256((lang + "\n" + text).encode("utf-8")).hexdigest()
    return f"{lang}-{digest[:10]}"


def studio_script(
    entries: list[VerifyEntry], rows: list[dict[str, Any]], lang: str, file_label: str
) -> tuple[str, int]:
    """(TSV text, lines): every word of the file that isn't rejected, in file order, with its
    current text; `source` = word id, its sources, then `verified` or `pending`."""
    by_id = {r["id"]: r for r in rows}
    out = [
        f"# Generated by `python -m tamka_ml.units verify --lang {lang}` from {file_label} and "
        f"content/lexicon/{lang}.jsonl. Do not edit: change the verify file and re-run.",
        "# Rejected words are left out. `pending` words aren't verified yet (recording them is "
        "fine for voice training; docs/07 → Owner verification file).",
        "\t".join(STUDIO_HEADER),
    ]
    seen: set[str] = set()
    n = 0
    for e in entries:
        row = by_id.get(e.id)
        if row is None or row.get("trust") == "rejected" or e.decision == "reject":
            continue
        text = " ".join(nfc(row["text"]).split())
        gloss = " ".join(nfc(row["gloss_en"]).split())
        if not text or text in seen or any(ch in text + gloss for ch in "|\t\r\n"):
            continue
        seen.add(text)
        signed = row.get("trust") == "verified" and bool(row.get("reviewed_by"))
        status = "verified" if signed else "pending"
        source = ",".join([e.id, *[str(s) for s in row.get("sources", [])], status])
        out.append("\t".join((studio_line_id(lang, text), text, gloss, source)))
        n += 1
    return "\n".join(out) + "\n", n
