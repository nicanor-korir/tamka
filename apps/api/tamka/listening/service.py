"""Listening tests (R-13, owner decision 14): blind A/B pairs rated by invited Nandi listeners.

The owner renders a test on the GPU box or the Mac (`python -m tamka_voices.eval_voice ...
--bundle`), which writes `listening-bundle.zip`: `manifest.json` (format `tamka-listening/1`)
and `clips/<opaque>.wav`. Only rendered clips are in it, never a model or its weights. The owner
uploads it on `/admin/listening`; nothing in it is trusted: the zip, the manifest and every WAV are
checked here, and the whole bundle is refused on the first problem (nothing is stored).

- **Clips** are stored privately (`listening/<test id>/<sha256[:16]>.wav`) and reach a listener
  only through short-lived signed URLs (`SIGNED_TTL_S`), on the listener's own page.
- **Invites**: one random token per listener (256 bits), shown to the admin once; only its sha256
  is stored. No account, no name, no email: the label is the admin's own note ("Listener 1").
  A link works until it expires (14 days by default, at most 30), is revoked, or the test is
  closed; any other token gets the same `404 invite_not_found`.
- **Answers**: per invite and pair, "A", "B" or "unsure" ("which one is a real person
  speaking?"). Answering again replaces the answer. The page never sends which clip is real.
- **Results**: per pair and per system, how many listeners answered (n), how often they picked
  the real take ("spotted") and how often the synthetic clip ("fooled"), with a Wilson 95%
  interval on the spotted rate (unsure answers left out of the rate). 50% means listeners can't
  tell the voice from the real one. Pairs share listeners, so the per-system interval treats
  answers as independent and is optimistic; read it as a guide, with n.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import random
import re
import secrets
import uuid
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from tamka.core.errors import ApiError
from tamka.models import (
    Language,
    ListeningAnswer,
    ListeningClip,
    ListeningInvite,
    ListeningPair,
    ListeningTest,
)
from tamka.storage import ObjectStore
from tamka.text import nfc
from tamka.voice.wav import MAX_BYTES as WAV_MAX_BYTES
from tamka.voice.wav import WavError, check_wav

FORMAT = "tamka-listening/1"
MAX_BUNDLE_BYTES = 96 * 1024 * 1024
MAX_UNZIPPED_BYTES = 160 * 1024 * 1024
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_PAIRS = 300
TITLE_MAX, TEXT_MAX, SYSTEM_MAX = 120, 500, 64
INVITES_PER_REQUEST = 10
INVITES_PER_TEST = 50
EXPIRY_DEFAULT_DAYS, EXPIRY_MAX_DAYS = 14, 30
SIGNED_TTL_S = 15 * 60
WAV_CONTENT_TYPE = "audio/wav"
CLIP_NAME = re.compile(r"^clips/[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.wav$")
PAIR_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._~-]{0,127}$")
SYSTEM_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
PICKS = ("A", "B", "unsure")
Z95 = 1.959963984540054


def _bad(message: str) -> ApiError:
    return ApiError(400, "invalid_bundle", message)


def now() -> datetime:
    return datetime.now(UTC)


# ───────────── the bundle ─────────────


def _read(zf: zipfile.ZipFile, name: str, limit: int) -> bytes | None:
    try:
        info = zf.getinfo(name)
    except KeyError:
        return None
    if info.is_dir() or info.file_size > limit:
        return None
    try:
        with zf.open(info) as f:
            data = f.read(limit + 1)
    except (zipfile.BadZipFile, ValueError, EOFError, OSError, RuntimeError):
        return None
    return data if len(data) <= limit else None


@dataclass
class Bundle:
    lang: str
    title: str
    pairs: list[dict[str, str]]
    clips: dict[str, tuple[bytes, int]] = field(default_factory=dict)  # name → (wav, ms)


def read_bundle(data: bytes) -> Bundle:
    """The checked bundle, or `400 invalid_bundle` / `413 bundle_too_large` saying why."""
    if len(data) > MAX_BUNDLE_BYTES:
        raise ApiError(413, "bundle_too_large", "The bundle is over 96 MB.")
    if not data.startswith(b"PK\x03\x04"):
        raise _bad("That isn't a zip file. Upload the listening-bundle.zip eval_voice wrote.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        infos = zf.infolist()
    except (zipfile.BadZipFile, ValueError, EOFError) as exc:
        raise _bad("The zip is damaged. Build the bundle again.") from exc
    if sum(i.file_size for i in infos) > MAX_UNZIPPED_BYTES:
        raise ApiError(413, "bundle_too_large", "The bundle unpacks to too much data.")
    raw = _read(zf, "manifest.json", MAX_MANIFEST_BYTES)
    if raw is None:
        raise _bad("The zip has no manifest.json.")
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _bad("manifest.json isn't valid JSON.") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise _bad(f"manifest.json isn't a {FORMAT} manifest.")
    lang = manifest.get("lang")
    if not isinstance(lang, str) or not 0 < len(lang) <= 16:
        raise _bad("manifest.json has no language.")
    title = manifest.get("title")
    title = nfc(" ".join(title.split())) if isinstance(title, str) else ""
    if not title:
        title = f"{lang} listening test"
    if len(title) > TITLE_MAX:
        raise _bad(f"The title is over {TITLE_MAX} characters.")
    pairs = manifest.get("pairs")
    if not isinstance(pairs, list) or not 0 < len(pairs) <= MAX_PAIRS:
        raise _bad(f"manifest.json needs 1 to {MAX_PAIRS} pairs.")
    bundle = Bundle(lang=lang, title=title, pairs=[])
    seen: set[str] = set()
    for n, pair in enumerate(pairs, 1):
        where = f"pair {n}"
        if not isinstance(pair, dict):
            raise _bad(f"{where} isn't an object.")
        key, text, system = pair.get("pair_id"), pair.get("text"), pair.get("system")
        a, b, real = pair.get("a"), pair.get("b"), pair.get("real")
        if not isinstance(key, str) or not PAIR_KEY.match(key) or key in seen:
            raise _bad(f"{where}: a missing, malformed or repeated pair_id.")
        seen.add(key)
        if not isinstance(text, str) or not text.strip() or len(text) > TEXT_MAX:
            raise _bad(f"{where}: the text is missing or too long.")
        if not isinstance(system, str) or not SYSTEM_NAME.match(system):
            raise _bad(f"{where}: a missing or malformed system name.")
        if real not in ("A", "B"):
            raise _bad(f"{where}: real must be A or B.")
        for clip in (a, b):
            if not isinstance(clip, str) or not CLIP_NAME.match(clip):
                raise _bad(f"{where}: clip names are clips/<name>.wav.")
        if a == b:
            raise _bad(f"{where}: A and B are the same clip.")
        for clip in (a, b):
            assert isinstance(clip, str)
            if clip in bundle.clips:
                continue
            wav = _read(zf, clip, WAV_MAX_BYTES)
            if wav is None:
                raise _bad(f"{where}: {clip} isn't in the zip (or is over 10 MB).")
            try:
                info = check_wav(wav)
            except WavError as exc:
                raise _bad(f"{where}: {clip} failed the WAV check ({exc}).") from exc
            bundle.clips[clip] = (wav, round(info.seconds * 1000))
        bundle.pairs.append(
            {
                "pair_id": key,
                "text": nfc(" ".join(text.split())),
                "system": system,
                "a": str(a),
                "b": str(b),
                "real": str(real),
            }
        )
    return bundle


def create_test(
    db: Session, store: ObjectStore, *, admin_id: uuid.UUID, data: bytes
) -> ListeningTest:
    """Check and store a bundle as a new open test (commits). `409 bundle_exists` for a bundle
    already uploaded."""
    digest = hashlib.sha256(data).hexdigest()
    bundle = read_bundle(data)
    if db.get(Language, bundle.lang) is None:
        raise ApiError(400, "invalid_bundle", f"Tamka has no language {bundle.lang!r}.")
    if db.scalar(select(ListeningTest.id).where(ListeningTest.bundle_sha256 == digest)):
        raise ApiError(409, "bundle_exists", "This bundle is uploaded already.")
    test = ListeningTest(
        lang=bundle.lang, title=bundle.title, bundle_sha256=digest, created_by=admin_id
    )
    db.add(test)
    db.flush()
    stored: list[str] = []
    try:
        clip_ids: dict[str, uuid.UUID] = {}
        for name, (wav, ms) in bundle.clips.items():
            sha = hashlib.sha256(wav).hexdigest()
            key = f"listening/{test.id}/{sha[:16]}.wav"
            if key not in stored:
                store.put(
                    key,
                    wav,
                    content_type=WAV_CONTENT_TYPE,
                    cache_control="private, max-age=900",
                    metadata={"source": "listening"},
                )
                stored.append(key)
            clip = ListeningClip(
                test_id=test.id, name=name, storage_key=key, sha256=sha, duration_ms=ms
            )
            db.add(clip)
            db.flush()
            clip_ids[name] = clip.id
        for n, p in enumerate(bundle.pairs, 1):
            db.add(
                ListeningPair(
                    test_id=test.id,
                    pair_key=p["pair_id"],
                    position=n,
                    text=p["text"],
                    system=p["system"],
                    clip_a=clip_ids[p["a"]],
                    clip_b=clip_ids[p["b"]],
                    real=p["real"],
                )
            )
        db.commit()
    except Exception:
        db.rollback()
        for key in stored:
            store.delete(key)
        raise
    return test


def get_test(db: Session, test_id: uuid.UUID) -> ListeningTest:
    test = db.get(ListeningTest, test_id)
    if test is None:
        raise ApiError(404, "test_not_found", "There's no such listening test.")
    return test


def close_test(db: Session, test: ListeningTest) -> None:
    if test.status != "closed":
        test.status = "closed"
        test.closed_at = now()
    db.commit()


def delete_test(db: Session, store: ObjectStore, test: ListeningTest) -> int:
    """Delete the test, its pairs, invites and answers, and its clips in storage (e.g. a speaker
    withdrew their consent). Returns how many clip objects were deleted (commits)."""
    keys = sorted(
        set(db.scalars(select(ListeningClip.storage_key).where(ListeningClip.test_id == test.id)))
    )
    db.delete(test)
    db.commit()
    for key in keys:
        store.delete(key)
    return len(keys)


# ───────────── invites ─────────────


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def invite_status(invite: ListeningInvite, test: ListeningTest, at: datetime) -> str:
    if invite.revoked_at is not None:
        return "revoked"
    if test.status == "closed":
        return "closed"
    if invite.expires_at <= at:
        return "expired"
    return "active"


def create_invites(
    db: Session, test: ListeningTest, count: int, expires_days: int
) -> list[tuple[ListeningInvite, str]]:
    """`count` new invites (labels "Listener N" after the existing ones) and their tokens, which
    are not stored and can't be shown again (commits)."""
    if test.status != "open":
        raise ApiError(
            409, "test_closed", "This test is closed. Upload a new bundle to test again."
        )
    have = db.scalar(
        select(func.count()).select_from(ListeningInvite).where(ListeningInvite.test_id == test.id)
    )
    have = int(have or 0)
    if have + count > INVITES_PER_TEST:
        raise ApiError(
            409, "too_many_invites", f"A test can have at most {INVITES_PER_TEST} invites."
        )
    expires = now() + timedelta(days=expires_days)
    out: list[tuple[ListeningInvite, str]] = []
    for n in range(have + 1, have + count + 1):
        token = secrets.token_urlsafe(32)
        invite = ListeningInvite(
            test_id=test.id,
            label=f"Listener {n}",
            token_sha256=token_hash(token),
            expires_at=expires,
        )
        db.add(invite)
        out.append((invite, token))
    db.commit()
    return out


def revoke_invite(db: Session, test: ListeningTest, invite_id: uuid.UUID) -> ListeningInvite:
    invite = db.get(ListeningInvite, invite_id)
    if invite is None or invite.test_id != test.id:
        raise ApiError(404, "invite_not_found", "There's no such invite.")
    if invite.revoked_at is None:
        invite.revoked_at = now()
    db.commit()
    return invite


NOT_FOUND = ("invite_not_found", "This listening link has expired or isn't valid any more.")


def open_invite(db: Session, token: str) -> tuple[ListeningInvite, ListeningTest]:
    """The live invite for a token. Unknown, expired, revoked and closed all get the same 404."""
    invite = (
        db.scalar(select(ListeningInvite).where(ListeningInvite.token_sha256 == token_hash(token)))
        if TOKEN.match(token)
        else None
    )
    test = db.get(ListeningTest, invite.test_id) if invite is not None else None
    if invite is None or test is None or invite_status(invite, test, now()) != "active":
        raise ApiError(404, *NOT_FOUND)
    return invite, test


# ───────────── the listener's page ─────────────


def listener_view(
    db: Session, store: ObjectStore, invite: ListeningInvite, test: ListeningTest
) -> dict[str, Any]:
    """The pairs in this listener's own order, with signed clip URLs and their own answers; never
    which clip is real, nor the system."""
    if invite.first_seen_at is None:
        invite.first_seen_at = now()
        db.commit()
    pairs = list(
        db.scalars(
            select(ListeningPair)
            .where(ListeningPair.test_id == test.id)
            .order_by(ListeningPair.position)
        )
    )
    random.Random(invite.id.hex).shuffle(pairs)
    clips = {
        c.id: c for c in db.scalars(select(ListeningClip).where(ListeningClip.test_id == test.id))
    }
    answers = {
        a.pair_id: a.picked
        for a in db.scalars(select(ListeningAnswer).where(ListeningAnswer.invite_id == invite.id))
    }

    def url(clip_id: uuid.UUID) -> str:
        return store.presigned_get_url(clips[clip_id].storage_key, SIGNED_TTL_S)

    return {
        "title": test.title,
        "lang": test.lang,
        "expires_at": invite.expires_at,
        "pairs": [
            {
                "id": p.id,
                "text": p.text,
                "a_url": url(p.clip_a),
                "b_url": url(p.clip_b),
                "picked": answers.get(p.id),
            }
            for p in pairs
        ],
        "answered": len(answers),
        "total": len(pairs),
    }


def answer(
    db: Session, invite: ListeningInvite, test: ListeningTest, pair_id: uuid.UUID, picked: str
) -> tuple[int, int]:
    """Save (or replace) the answer; returns (answered, total)."""
    pair = db.get(ListeningPair, pair_id)
    if pair is None or pair.test_id != test.id:
        raise ApiError(404, "pair_not_found", "There's no such pair in this test.")
    stmt = insert(ListeningAnswer).values(invite_id=invite.id, pair_id=pair.id, picked=picked)
    db.execute(
        stmt.on_conflict_do_update(
            index_elements=["invite_id", "pair_id"],
            set_={"picked": stmt.excluded.picked, "answered_at": func.now()},
        )
    )
    db.commit()
    answered = db.scalar(
        select(func.count())
        .select_from(ListeningAnswer)
        .where(ListeningAnswer.invite_id == invite.id)
    )
    total = db.scalar(
        select(func.count()).select_from(ListeningPair).where(ListeningPair.test_id == test.id)
    )
    return int(answered or 0), int(total or 0)


# ───────────── results ─────────────


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    """Wilson score interval for k successes out of n (None for n = 0)."""
    if n <= 0:
        return None
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


@dataclass
class Tally:
    spotted: int = 0  # picked the real take
    fooled: int = 0  # picked the synthetic clip
    unsure: int = 0
    listeners: set[uuid.UUID] = field(default_factory=set)

    def add(self, invite_id: uuid.UUID, picked: str, real: str) -> None:
        self.listeners.add(invite_id)
        if picked == "unsure":
            self.unsure += 1
        elif picked == real:
            self.spotted += 1
        else:
            self.fooled += 1

    def out(self) -> dict[str, Any]:
        decided = self.spotted + self.fooled
        ci = wilson(self.spotted, decided)
        return {
            "n": len(self.listeners),
            "spotted": self.spotted,
            "fooled": self.fooled,
            "unsure": self.unsure,
            "spotted_rate": round(self.spotted / decided, 3) if decided else None,
            "ci_low": round(ci[0], 3) if ci else None,
            "ci_high": round(ci[1], 3) if ci else None,
        }


def results(db: Session, test: ListeningTest) -> dict[str, Any]:
    pairs = list(
        db.scalars(
            select(ListeningPair)
            .where(ListeningPair.test_id == test.id)
            .order_by(ListeningPair.position)
        )
    )
    rows = db.execute(
        select(ListeningAnswer.invite_id, ListeningAnswer.pair_id, ListeningAnswer.picked)
        .join(ListeningPair, ListeningPair.id == ListeningAnswer.pair_id)
        .where(ListeningPair.test_id == test.id)
    ).all()
    by_pair: dict[uuid.UUID, Tally] = defaultdict(Tally)
    by_system: dict[str, Tally] = defaultdict(Tally)
    everyone: set[uuid.UUID] = set()
    real = {p.id: (p.real, p.system) for p in pairs}
    for invite_id, pair_id, picked in rows:
        answer_real, system = real[pair_id]
        by_pair[pair_id].add(invite_id, picked, answer_real)
        by_system[system].add(invite_id, picked, answer_real)
        everyone.add(invite_id)
    systems = sorted({p.system for p in pairs})
    return {
        "listeners": len(everyone),
        "pairs": [
            {"id": p.id, "pair_key": p.pair_key, "text": p.text, "system": p.system}
            | by_pair[p.id].out()
            for p in pairs
        ],
        "systems": [
            {"system": s, "pairs": sum(1 for p in pairs if p.system == s)} | by_system[s].out()
            for s in systems
        ],
    }


def summary(db: Session, test: ListeningTest) -> dict[str, Any]:
    at = now()
    invites = list(db.scalars(select(ListeningInvite).where(ListeningInvite.test_id == test.id)))
    pairs = db.scalar(
        select(func.count()).select_from(ListeningPair).where(ListeningPair.test_id == test.id)
    )
    listeners = db.scalar(
        select(func.count(func.distinct(ListeningAnswer.invite_id)))
        .select_from(ListeningAnswer)
        .join(ListeningPair, ListeningPair.id == ListeningAnswer.pair_id)
        .where(ListeningPair.test_id == test.id)
    )
    return {
        "id": test.id,
        "lang": test.lang,
        "title": test.title,
        "status": test.status,
        "created_at": test.created_at,
        "closed_at": test.closed_at,
        "pairs": int(pairs or 0),
        "invites": len(invites),
        "active_invites": sum(1 for i in invites if invite_status(i, test, at) == "active"),
        "listeners": int(listeners or 0),
    }


def invites_of(db: Session, test: ListeningTest) -> list[dict[str, Any]]:
    at = now()
    counts = dict(
        db.execute(
            select(ListeningAnswer.invite_id, func.count())
            .join(ListeningInvite, ListeningInvite.id == ListeningAnswer.invite_id)
            .where(ListeningInvite.test_id == test.id)
            .group_by(ListeningAnswer.invite_id)
        ).all()
    )
    invites = db.scalars(
        select(ListeningInvite)
        .where(ListeningInvite.test_id == test.id)
        .order_by(
            ListeningInvite.created_at,
            func.char_length(ListeningInvite.label),
            ListeningInvite.label,
        )
    )
    return [
        {
            "id": i.id,
            "label": i.label,
            "status": invite_status(i, test, at),
            "created_at": i.created_at,
            "expires_at": i.expires_at,
            "first_seen_at": i.first_seen_at,
            "answered": int(counts.get(i.id, 0)),
        }
        for i in invites
    ]
