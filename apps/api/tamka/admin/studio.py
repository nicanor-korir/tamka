"""Import studio recordings (R-11; docs/05-API.md → Admin → Studio import).

Owner, 2026-11-25: the takes recorded in the local voice studio (research/voices/studio) may be
published as native word clips. The admin exports a zip on their Mac (`python -m
tamka_voices.studio export-clips`) and uploads it here: `POST /v1/admin/audio/studio-import` (the
"Import studio recordings" panel on /admin/audio) or `python -m tamka.admin import-clips`.

The zip holds `manifest.json` (format `tamka-studio-clips/1`) and `clips/<line id>.wav`. Nothing in
it is trusted: the zip, the manifest and every WAV are checked again here.

- **Who.** Each clip is stored as a native word clip recorded by the importing admin, under their
  current voice consent (docs/09 → Voice recording), with credit: `403 consent_required` without a
  consent and `403 credit_required` if it doesn't credit them. Learners see the consent's credit
  name. Withdrawing that consent deletes these clips like any other recording.
- **Checks per clip** (a failing clip is skipped with a reason; the rest go on): the lexeme exists,
  is in the manifest's language and still reads exactly as the take says (NFC); the WAV is in the
  zip, matches its sha256 and passes the studio's WAV rules (`tamka.voice.wav`); ffmpeg converts it
  to Opus 24 kbps (`tamka.voice.transcode`, at most 15 s).
- **Idempotent.** The same take (same WAV sha256) imported again changes nothing. A different take
  for a word replaces the admin's earlier import of it (the old clip is deleted and logged, as
  when a reviewer records again). Other native clips of the word (a reviewer's recording, the
  offline uploader's) are kept and the word is skipped, unless `replace_existing` is set: then they
  are deleted (logged) and the import takes their place.
- Every upload and deletion is logged in `voice_events`; each clip commits on its own, so a run cut
  short keeps what it did and running it again finishes the rest.

Learners hear these clips through the usual gates (`tamka.voice.clips`): only where the word is
shown (verified content), native first, current for the word's revision, "native only" respected.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from tamka.models import AudioAsset, AudioSource, Language, Lexeme, VoiceConsent
from tamka.storage import IMMUTABLE_CACHE_CONTROL, ObjectStore, audio_key
from tamka.text import nfc
from tamka.voice import service
from tamka.voice.service import VoiceError
from tamka.voice.transcode import OPUS_CONTENT_TYPE, OPUS_EXT, TranscodeError, Transcoder
from tamka.voice.wav import MAX_BYTES as WAV_MAX_BYTES
from tamka.voice.wav import WavError, check_wav

FORMAT = "tamka-studio-clips/1"
MAX_ZIP_BYTES = 64 * 1024 * 1024  # 300+ word takes at 48 kHz; tamka.core.bodylimit allows this
MAX_UNZIPPED_BYTES = 128 * 1024 * 1024  # what the entries may add up to (WAV barely compresses)
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_CLIPS = 400
CLIP_FILE = re.compile(r"^clips/[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.wav$")
LINE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
# The studio's two required consent boxes (research/voices tamka_voices.studio.store).
STUDIO_REQUIRED = ("adult", "train_tts")

Outcome = Literal["imported", "replaced", "skipped"]

# Why a clip was skipped, in words (the page and the CLI show these).
REASONS: dict[str, str] = {
    "bad_entry": "the manifest entry is incomplete",
    "duplicate": "the word is in the zip twice; the first take was used",
    "unknown_word": "no such word in Tamka",
    "wrong_language": "the word is in another language",
    "text_changed": "the word is written differently now; record it again",
    "missing_file": "the WAV isn't in the zip",
    "sha256_mismatch": "the WAV doesn't match its checksum",
    "invalid_wav": "the WAV failed the studio's checks",
    "already_imported": "this take is in Tamka already",
    "has_native_clip": "the word has a native recording already (tick replace to use this take)",
    "invalid_audio": "ffmpeg couldn't read the WAV",
    "recording_too_long": "longer than 15 s",
    "transcoder_busy": "the transcoder was busy; import again",
    "transcoder_unavailable": "ffmpeg isn't available on the server",
}


@dataclass(frozen=True)
class ClipResult:
    line_id: str
    lexeme_id: str | None
    text: str | None
    outcome: Outcome
    reason: str | None = None  # a REASONS key (skipped only)
    detail: str | None = None  # e.g. what the WAV check said
    asset_id: uuid.UUID | None = None

    def line(self) -> str:
        """One line of CLI output."""
        what = f"{self.line_id} → {self.lexeme_id or '?'}"
        if self.outcome == "skipped":
            why = REASONS.get(self.reason or "", self.reason or "skipped")
            return f"skip {what}: {why}{f' ({self.detail})' if self.detail else ''}"
        return f"{self.outcome} {what}"


@dataclass
class ImportReport:
    speaker: str
    lang: str
    results: list[ClipResult] = field(default_factory=list)

    def count(self, outcome: Outcome) -> int:
        return sum(1 for r in self.results if r.outcome == outcome)

    def summary(self) -> str:
        return (
            f"{self.lang} ({self.speaker}): {self.count('imported')} imported, "
            f"{self.count('replaced')} replaced, {self.count('skipped')} skipped"
        )


# ───────────── the zip ─────────────


def _bad(code: str, message: str, status: int = 400) -> VoiceError:
    return VoiceError(status, code, message)


def open_zip(data: bytes) -> zipfile.ZipFile:
    if len(data) > MAX_ZIP_BYTES:
        raise _bad(
            "zip_too_large", f"The zip is over {MAX_ZIP_BYTES // (1024 * 1024)} MB.", status=413
        )
    if not data.startswith(b"PK\x03\x04"):
        raise _bad("invalid_zip", "That isn't a zip file. Upload the zip export-clips wrote.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        infos = zf.infolist()
    except (zipfile.BadZipFile, ValueError, EOFError) as exc:
        raise _bad("invalid_zip", "The zip is damaged. Export it again.") from exc
    if sum(i.file_size for i in infos) > MAX_UNZIPPED_BYTES:
        raise _bad("zip_too_large", "The zip unpacks to too much data.", status=413)
    return zf


def read_entry(zf: zipfile.ZipFile, name: str, limit: int) -> bytes | None:
    """An entry's bytes, read no further than `limit` (None if missing or larger)."""
    try:
        info = zf.getinfo(name)
    except KeyError:
        return None
    if info.file_size > limit or info.is_dir():
        return None
    try:
        with zf.open(info) as f:
            data = f.read(limit + 1)
    except (zipfile.BadZipFile, ValueError, EOFError, OSError, RuntimeError):
        return None
    return data if len(data) <= limit else None


def read_manifest(zf: zipfile.ZipFile) -> dict[str, Any]:
    raw = read_entry(zf, "manifest.json", MAX_MANIFEST_BYTES)
    if raw is None:
        raise _bad("invalid_manifest", "The zip has no manifest.json. Export it again.")
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _bad("invalid_manifest", "manifest.json isn't valid JSON.") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise _bad("invalid_manifest", f"manifest.json isn't a {FORMAT} manifest.")
    if not isinstance(manifest.get("lang"), str) or not isinstance(manifest.get("speaker"), str):
        raise _bad("invalid_manifest", "manifest.json has no language or speaker.")
    clips = manifest.get("clips")
    if not isinstance(clips, list):
        raise _bad("invalid_manifest", "manifest.json has no clip list.")
    if len(clips) > MAX_CLIPS:
        raise _bad("invalid_manifest", f"At most {MAX_CLIPS} clips per zip.")
    consent = manifest.get("consent")
    agreed = consent.get("agreed") if isinstance(consent, dict) else None
    if (
        not isinstance(agreed, dict)
        or consent.get("withdrawn")  # type: ignore[union-attr]
        or not all(agreed.get(k) is True for k in STUDIO_REQUIRED)
    ):
        raise _bad(
            "studio_consent_missing",
            "The manifest has no studio consent record for the speaker. Export it again.",
        )
    return manifest


# ───────────── consent ─────────────


def import_consent(db: Session, admin_id: uuid.UUID) -> VoiceConsent:
    """The admin's current voice consent, with credit (403 otherwise)."""
    consent = service.current_consent(db, admin_id)
    if consent is None:
        raise _bad(
            "consent_required",
            "Give your voice consent first (with credit), then import.",
            status=403,
        )
    if not consent.credit or not consent.credit_name:
        raise _bad(
            "credit_required",
            "Your voice consent doesn't credit you. Give it again with credit ticked.",
            status=403,
        )
    return consent


# ───────────── importing ─────────────


def _same_text(a: str, b: str) -> bool:
    return " ".join(nfc(a).split()) == " ".join(nfc(b).split())


def _delete_clip(db: Session, store: ObjectStore, asset: AudioAsset, by: uuid.UUID) -> None:
    """Delete a native clip the import replaces: a reviewer's through the usual path (logged
    against them), the offline uploader's (no recorder) here, logged against the admin."""
    if asset.recorded_by is not None:
        service.delete_recording(db, store, asset)
        return
    shared = db.scalar(
        select(
            exists().where(AudioAsset.storage_key == asset.storage_key, AudioAsset.id != asset.id)
        )
    )
    if not shared:
        store.delete(asset.storage_key)
    asset_id, lexeme_id = asset.id, asset.lexeme_id
    db.delete(asset)
    db.flush()
    service.log(db, by, "recording_deleted", asset_id=asset_id, lexeme_id=lexeme_id)


def import_clip(
    db: Session,
    store: ObjectStore,
    transcode: Transcoder,
    zf: zipfile.ZipFile,
    entry: Any,
    *,
    lang: str,
    consent: VoiceConsent,
    replace_existing: bool,
) -> ClipResult:
    """One manifest entry (the caller commits)."""
    if not isinstance(entry, dict):
        return ClipResult("?", None, None, "skipped", "bad_entry")
    line_id, lexeme_id, text = entry.get("line_id"), entry.get("lexeme_id"), entry.get("text")
    name, sha = entry.get("file"), entry.get("sha256")
    if not (
        isinstance(line_id, str)
        and LINE_ID.match(line_id)
        and isinstance(lexeme_id, str)
        and 0 < len(lexeme_id) <= 128
        and isinstance(text, str)
        and isinstance(name, str)
        and CLIP_FILE.match(name)
        and isinstance(sha, str)
        and SHA256.match(sha)
    ):
        safe_line = line_id if isinstance(line_id, str) and LINE_ID.match(line_id) else "?"
        return ClipResult(safe_line, None, None, "skipped", "bad_entry")

    def skip(reason: str, detail: str | None = None) -> ClipResult:
        return ClipResult(line_id, lexeme_id, nfc(text), "skipped", reason, detail)

    lexeme = db.get(Lexeme, lexeme_id)
    if lexeme is None:
        return skip("unknown_word")
    if lexeme.lang != lang:
        return skip("wrong_language")
    if not _same_text(text, lexeme.text):
        return skip("text_changed")
    wav = read_entry(zf, name, WAV_MAX_BYTES)
    if wav is None:
        return skip("missing_file")
    if hashlib.sha256(wav).hexdigest() != sha:
        return skip("sha256_mismatch")
    try:
        check_wav(wav)
    except WavError as exc:
        return skip("invalid_wav", str(exc))

    target = service.lexeme_target(lexeme)
    native = list(
        db.scalars(
            select(AudioAsset)
            .where(AudioAsset.lexeme_id == lexeme.id, AudioAsset.source == AudioSource.native)
            .order_by(AudioAsset.created_at, AudioAsset.id)
            .with_for_update()
        )
    )
    own = [a for a in native if a.recorded_by == consent.user_id and a.studio_sha256 is not None]
    others = [a for a in native if a not in own]
    same = next((a for a in own if a.studio_sha256 == sha), None)
    if same is not None:
        # The text still matches (checked above): a clip pinned to an earlier revision of the
        # word fits again, as when a reviewer uploads the same recording again.
        service.confirm_recording(db, same, target, consent.user_id)
        return skip("already_imported")
    if others and not replace_existing:
        return skip("has_native_clip")
    try:
        clip = transcode(wav, "audio/wav")
    except TranscodeError as exc:
        return skip(exc.code)

    key = audio_key(lang, lexeme.id, "native", clip.sha256, OPUS_EXT)

    def put() -> None:
        store.put(
            key,
            clip.data,
            content_type=OPUS_CONTENT_TYPE,
            cache_control=IMMUTABLE_CACHE_CONTROL,
            metadata={"source": "native"},
        )

    put()
    replaced = own + others
    for old in replaced:
        _delete_clip(db, store, old, consent.user_id)
    if any(old.storage_key == key for old in replaced):
        put()  # a deletion above removed the object this clip shares
    asset = AudioAsset(
        lexeme_id=lexeme.id,
        source=AudioSource.native,
        storage_key=key,
        sha256=clip.sha256,
        duration_ms=clip.duration_ms,
        speaker=consent.credit_name,
        recorded_by=consent.user_id,
        consent_id=consent.id,
        lexeme_revision=target.revision,
        studio_sha256=sha,
        studio_line=line_id,
    )
    db.add(asset)
    db.flush()
    service.log(db, consent.user_id, "recording_uploaded", asset_id=asset.id, lexeme_id=lexeme.id)
    service.refresh(db, target)
    outcome: Outcome = "replaced" if replaced else "imported"
    return ClipResult(line_id, lexeme.id, lexeme.text, outcome, asset_id=asset.id)


def import_zip(
    db: Session,
    store: ObjectStore,
    transcode: Transcoder,
    *,
    admin_id: uuid.UUID,
    data: bytes,
    replace_existing: bool = False,
) -> ImportReport:
    """Check the zip and import every clip in it (module doc). Commits once per clip."""
    consent = import_consent(db, admin_id)
    zf = open_zip(data)
    manifest = read_manifest(zf)
    lang = manifest["lang"]
    if db.get(Language, lang) is None:
        raise _bad("unknown_language", f"Tamka has no language {lang!r}.")
    report = ImportReport(speaker=manifest["speaker"][:64], lang=lang)
    seen: set[str] = set()
    for entry in manifest["clips"]:
        lexeme_id = entry.get("lexeme_id") if isinstance(entry, dict) else None
        if isinstance(lexeme_id, str) and lexeme_id in seen:
            line_id = entry.get("line_id")
            report.results.append(
                ClipResult(
                    line_id if isinstance(line_id, str) and LINE_ID.match(line_id) else "?",
                    lexeme_id,
                    None,
                    "skipped",
                    "duplicate",
                )
            )
            continue
        if isinstance(lexeme_id, str):
            seen.add(lexeme_id)
        try:
            result = import_clip(
                db,
                store,
                transcode,
                zf,
                entry,
                lang=lang,
                consent=consent,
                replace_existing=replace_existing,
            )
        except Exception:
            db.rollback()
            raise
        db.commit()  # this clip's changes (or none), and its row locks go
        report.results.append(result)
    return report


def imported_count(db: Session, admin_id: uuid.UUID | None = None) -> int:
    """How many studio clips Tamka holds (by one admin, or by anyone)."""
    stmt = select(func.count()).select_from(AudioAsset).where(AudioAsset.studio_sha256.is_not(None))
    if admin_id is not None:
        stmt = stmt.where(AudioAsset.recorded_by == admin_id)
    return int(db.scalar(stmt) or 0)
