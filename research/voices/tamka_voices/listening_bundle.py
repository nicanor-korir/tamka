"""The blind A/B listening test as a bundle for Tamka's `/admin/listening` (R-13, decision 14).

    uv run python -m tamka_voices.eval_voice --config configs/finetune.kln-nandi.yaml \\
        --speaker <id> --page-only --bundle [--title "Nandi voice, round 1"]

writes `listen/listening-bundle.zip` next to `listen.html`: the same pairs as the page
(`eval_voice.make_pairs`: one real take and one synthetic clip per pair, A/B order from the
config's seed) and nothing else:

- `manifest.json` (format `tamka-listening/1`): lang, title, created_at and per pair its id, text,
  system, the two clip files and which one is real (`real`: "A" | "B"; the server keeps it and
  never sends it to a listener);
- `clips/<opaque>.wav`: the rendered clips already on the page (trimmed and levelled), renamed to
  a hash so a file name never says which system made it or which one is real.

**Never in it:** a model, its weights or LoRA, the reference prompt, the dataset, or any real take
that isn't one side of a pair. The owner uploads the zip on `/admin/listening` and invites
listeners there (docs/05 → Admin → Listening tests; docs/09 → Listening tests).
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

FORMAT = "tamka-listening/1"
BUNDLE_NAME = "listening-bundle.zip"


class BundleError(ValueError):
    pass


def opaque_name(seed: int, clip_id: str) -> str:
    return "clips/" + hashlib.sha256(f"{seed}:{clip_id}".encode()).hexdigest()[:16] + ".wav"


def write_bundle(
    rows: Sequence[dict[str, Any]],
    pairs: Sequence[dict[str, Any]],
    listen_dir: Path,
    *,
    lang: str,
    title: str,
    seed: int,
    out: Path | None = None,
) -> Path:
    """Zip the pairs' clips and a manifest; returns the zip's path."""
    if not pairs:
        raise BundleError("no A/B pairs (no synthetic clip has a real take): nothing to share")
    by_clip = {r["clip_id"]: r for r in rows}
    files: dict[str, Path] = {}
    entries: list[dict[str, str]] = []
    for p in pairs:
        names: list[str] = []
        for side in ("a", "b"):
            row = by_clip.get(p[side])
            if row is None or not row.get("file"):
                raise BundleError(f"{p['pair_id']}: clip {p[side]} has no rendered file")
            path = listen_dir / row["file"]
            if not path.is_file():
                raise BundleError(f"{p['pair_id']}: {path} is missing (render again)")
            name = opaque_name(seed, p[side])
            files[name] = path
            names.append(name)
        entries.append(
            {
                "pair_id": hashlib.sha256(f"{seed}:{p['pair_id']}".encode()).hexdigest()[:20],
                "text": str(p["text"]),
                "system": str(p["system"]),
                "a": names[0],
                "b": names[1],
                "real": str(p["real"]),
            }
        )
    manifest = {
        "format": FORMAT,
        "lang": lang,
        "title": title,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "pairs": entries,
    }
    target = out or listen_dir / BUNDLE_NAME
    part = target.with_name(target.name + ".part")
    with zipfile.ZipFile(part, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        for name, path in sorted(files.items()):
            zf.write(path, name)
    part.replace(target)
    return target
