"""`studio add-speaker`: a second speaker (owner decision 8: his wife) with her own consent.

    uv run python -m tamka_voices.studio add-speaker --id <id> [--name-on-credit "<name>"]

Creates `recordings/<id>/` and walks the speaker through the studio consent form in the
terminal: the same boxes as on the page (`store.CONSENT_TEXT`: 18 or over and TTS training,
required; a voice in the product, credit by name, sharing the recordings, optional), nothing
pre-ticked, each answered by the speaker typing "yes" or "no". The answers are saved to
`recordings/<id>/consent.json` (git-ignored, never uploaded). Until both required boxes are "yes"
nothing is saved and the studio refuses her takes (`Store.has_consent`). Withdrawal works as for
any speaker: `--delete-speaker <id>`.

The speaker id is a short label (a-z, 0-9, - or _), not a name; the optional credit name is kept
only in her consent.json.
"""

from __future__ import annotations

import argparse
import sys
import textwrap
from collections.abc import Callable, Sequence

from tamka_voices.studio import StudioPaths
from tamka_voices.studio.store import CONSENT_TEXT, Store, StoreError, check_speaker

Ask = Callable[[str], str]


def _yes_no(ask: Ask, prompt: str) -> bool:
    while True:
        answer = ask(f"{prompt} [yes/no]: ").strip().lower()
        if answer in ("yes", "y"):
            return True
        if answer in ("no", "n"):
            return False
        print("Please type yes or no.")


def add_speaker(
    paths: StudioPaths,
    speaker: str,
    credit_name: str | None,
    *,
    ask: Ask = input,
    again: bool = False,
) -> int:
    store = Store(paths.recordings)
    try:
        check_speaker(speaker)
    except StoreError as exc:
        print(f"Not added: {exc}", file=sys.stderr)
        return 1
    if store.has_consent(speaker) and not again:
        print(f"{speaker} already has a consent record. Use --again to answer the form again.")
        return 0
    print(textwrap.fill(CONSENT_TEXT["intro"].replace("<speaker>", speaker), 88))
    print()
    print(f"The speaker ({speaker}) answers each question herself or himself.")
    answers: dict[str, bool] = {}
    for box in CONSENT_TEXT["boxes"]:
        tag = "required" if box["required"] else "optional"
        print()
        print(textwrap.fill(f"{box['label']} ({tag})", 88))
        answers[box["key"]] = _yes_no(ask, "Do you agree?")
        if box["required"] and not answers[box["key"]]:
            print()
            print("This one is required to record. Nothing was saved; the studio won't record")
            print(f"for {speaker}. Run add-speaker again whenever you like.")
            return 1
    name = credit_name
    if answers.get("credit") and not (name and name.strip()):
        name = ask("The name to credit: ").strip()
    print()
    print(textwrap.fill(CONSENT_TEXT["withdraw"].replace("<speaker>", speaker), 88))
    try:
        store.speaker_dir(speaker).mkdir(parents=True, exist_ok=True)
        record = store.save_consent(speaker, answers, name if answers.get("credit") else None)
    except StoreError as exc:
        print(f"Not saved: {exc}", file=sys.stderr)
        return 1
    print()
    print(f"Saved {store.speaker_dir(speaker) / 'consent.json'} ({record['version']}).")
    print(f"Choose {speaker} under Speaker in the studio to record.")
    return 0


def main(argv: Sequence[str], paths: StudioPaths, ask: Ask = input) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tamka_voices.studio add-speaker",
        description="Add a speaker and record their own consent (asked in the terminal).",
    )
    parser.add_argument("--id", required=True, help="a-z, 0-9, - or _ (not a name)")
    parser.add_argument("--name-on-credit", help="the name to credit, if they tick credit")
    parser.add_argument("--again", action="store_true", help="answer the consent form again")
    args = parser.parse_args(list(argv))
    return add_speaker(paths, args.id, args.name_on_credit, ask=ask, again=args.again)
