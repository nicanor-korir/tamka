"""The studio's command line. Run from research/voices:

uv run python -m tamka_voices.studio                     # start the studio (same as `serve`)
uv run python -m tamka_voices.studio serve --port 8765
uv run python -m tamka_voices.studio report [--json]     # totals per language
uv run python -m tamka_voices.studio build-script        # regenerate 00-verified-lessons.tsv
uv run python -m tamka_voices.studio --delete-speaker NAME   # withdraw: delete their folder
uv run python -m tamka_voices.studio export-clips --speaker NAME --lang LANG [--out FILE.zip]
                                                         # word and corpus-sentence takes → zip(s)
                                                         # for /admin/audio
uv run --extra corpus python -m tamka_voices.studio build-corpus-script --lang kln-nandi
                                                         # R-13: 30-corpus-candidates.tsv
uv run python -m tamka_voices.studio add-speaker --id ID [--name-on-credit NAME]
                                                         # a new speaker and their own consent
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence

from tamka_voices.studio import (
    RECORDINGS_DIR,
    StudioPaths,
    build_script,
    corpus,
    export_clips,
    speakers,
)
from tamka_voices.studio.report import render, totals
from tamka_voices.studio.server import DEFAULT_PORT, serve
from tamka_voices.studio.store import Store, StoreError


def delete_speaker(
    paths: StudioPaths, speaker: str, ask: Callable[[str], str] = input, yes: bool = False
) -> int:
    store = Store(paths.recordings)

    def confirm(summary: str) -> bool:
        print(f"This permanently deletes {summary}")
        if yes:
            return True
        return ask(f"Type the speaker name ({speaker}) to confirm: ").strip() == speaker

    try:
        deleted = store.delete_speaker(speaker, confirm)
    except StoreError as exc:
        print(f"Not deleted: {exc}", file=sys.stderr)
        return 1
    print("Deleted." if deleted else "Not deleted (the name didn't match).")
    return 0 if deleted else 1


def main(argv: Sequence[str] | None = None, paths: StudioPaths | None = None) -> int:
    paths = paths or StudioPaths()
    parser = argparse.ArgumentParser(
        prog="python -m tamka_voices.studio", description="Tamka's local voice recording studio"
    )
    parser.add_argument(
        "--delete-speaker",
        metavar="NAME",
        help=f"delete NAME's folder under {RECORDINGS_DIR} (asks first) and exit",
    )
    parser.add_argument("--yes", action="store_true", help="with --delete-speaker: don't ask")
    sub = parser.add_subparsers(dest="command")
    p_serve = sub.add_parser("serve", help="start the studio on 127.0.0.1 (the default)")
    p_serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_report = sub.add_parser("report", help="per-language totals")
    p_report.add_argument("--json", action="store_true")
    sub.add_parser("build-script", help="regenerate scripts/<lang>/00-verified-lessons.tsv")
    sub.add_parser(
        "build-corpus-script",
        help="R-13: scripts/<lang>/30-corpus-candidates.tsv from the USIU corpus",
        add_help=False,
    )
    sub.add_parser(
        "add-speaker", help="a new speaker folder and their own consent.json", add_help=False
    )
    sub.add_parser(
        "export-clips",
        help="zip a speaker's word takes as native clips for /admin/audio",
        add_help=False,
    )
    args, rest = parser.parse_known_args(argv)

    if args.delete_speaker:
        return delete_speaker(paths, args.delete_speaker, yes=args.yes)
    if args.command == "report":
        rows = totals(paths)
        if args.json:
            print(json.dumps([r.to_json() for r in rows], ensure_ascii=False, indent=2))
        else:
            print(render(rows))
        return 0
    if args.command == "export-clips":
        return export_clips.main(rest, paths)
    if args.command == "build-corpus-script":
        return corpus.main(rest, paths)
    if args.command == "add-speaker":
        return speakers.main(rest, paths)
    if args.command == "build-script":
        return build_script.main(["--scripts", str(paths.scripts), *rest])
    if rest:
        parser.error(f"unrecognised arguments: {' '.join(rest)}")
    serve(paths, getattr(args, "port", DEFAULT_PORT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
