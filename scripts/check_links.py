#!/usr/bin/env python3
"""Link check for the README and the docs (M7-05). Standard library only.

    python scripts/check_links.py [PATH ...] [--external] [--root DIR]

PATHs are Markdown files or directories (searched for *.md); default: README.md, CLAUDE.md,
KICKOFF_PROMPT.md, docs/, research/ and evals/README.md.

- **Relative links** (Markdown links and images, reference definitions, and `href`/`src` in inline
  HTML such as `<picture>`) must point at a file or directory that exists. A `#fragment` on a
  Markdown target (or on the same file) must match a heading there, slugged the way GitHub does,
  or an explicit `<a id>`/`<a name>`. A leading `/` is the repository root, as on GitHub.
  Any broken relative link fails (exit 1): these are offline and deterministic, so CI blocks on them.
- **External links** (http/https) are only listed unless `--external` is given; then each is fetched
  (HEAD, then GET) and failures are reported as warnings. They never fail the run: the web is
  flaky and some sites refuse bots. `--skip-host` (repeatable) leaves hosts out, e.g. private ones.

Links inside fenced code blocks and inline code are ignored.
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATHS = [
    "README.md",
    "CLAUDE.md",
    "KICKOFF_PROMPT.md",
    "docs",
    "research",
    "evals/README.md",
]
SKIP_DIRS = {"node_modules", ".git", ".next", "out", ".venv", "worktrees"}
# Private or login-only hosts: listed, never fetched.
DEFAULT_SKIP_HOSTS = {"claude.ai", "localhost", "127.0.0.1"}

FENCE = re.compile(r"^\s{0,3}(```|~~~)")
INLINE_CODE = re.compile(r"(`+)(?:(?!\1).)+?\1")
# [text](target "title") and ![alt](target); the target may be wrapped in <>.
MD_LINK = re.compile(
    r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*(<[^>]+>|[^)\s]+)(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*\)"
)
REF_DEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(<[^>]+>|\S+)")
HTML_ATTR = re.compile(r"\b(?:href|src|srcset)\s*=\s*\"([^\"]+)\"")
HTML_ANCHOR = re.compile(r"<a\s[^>]*\b(?:id|name)\s*=\s*\"([^\"]+)\"")
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")


@dataclass(frozen=True)
class Link:
    source: Path
    line: int
    target: str


@dataclass(frozen=True)
class Problem:
    link: Link
    message: str

    def __str__(self) -> str:
        return f"{display(self.link.source)}:{self.link.line}: {self.link.target}: {self.message}"


def display(path: Path) -> str:
    """The path relative to the working directory when it's inside it."""
    try:
        return str(path.resolve().relative_to(Path.cwd()))
    except ValueError:
        return str(path)


def markdown_files(paths: Iterable[Path]) -> Iterator[Path]:
    for path in paths:
        if path.is_dir():
            for md in sorted(path.rglob("*.md")):
                if not SKIP_DIRS.intersection(md.relative_to(path).parts):
                    yield md
        elif path.suffix == ".md" and path.exists():
            yield path


def prose_lines(text: str, *, keep_code: bool = False) -> Iterator[tuple[int, str]]:
    """(line number, line) outside fenced code blocks, with inline code removed unless keep_code."""
    fence: str | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        match = FENCE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = marker
            elif marker == fence:
                fence = None
            continue
        if fence is None:
            yield number, line if keep_code else INLINE_CODE.sub("", line)


def links_in(path: Path) -> list[Link]:
    found: list[Link] = []
    for number, line in prose_lines(path.read_text(encoding="utf-8")):
        targets = [m.group(1) for m in MD_LINK.finditer(line)]
        targets += [m.group(1) for m in REF_DEF.finditer(line)]
        for m in HTML_ATTR.finditer(line):
            # srcset: "a.png 1x, b.png 2x"
            targets += [
                part.strip().split(" ")[0]
                for part in m.group(1).split(",")
                if part.strip()
            ]
        for target in targets:
            target = target.strip("<>")
            if target:
                found.append(Link(path, number, target))
    return found


def strip_markup(heading: str) -> str:
    text = re.sub(
        r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading
    )  # links and images → their text
    text = re.sub(r"<[^>]+>", "", text)  # inline HTML tags
    return text.replace("`", "").replace("*", "").replace("~~", "")


def github_slug(heading: str) -> str:
    """GitHub's heading anchor: lower case, punctuation and symbols dropped, spaces → hyphens."""
    out = []
    for ch in strip_markup(heading).strip().lower():
        if ch == " ":
            out.append("-")
        elif ch in "-_" or (
            unicodedata.category(ch)[0] in "LNM" and not 0xFE00 <= ord(ch) <= 0xFE0F
        ):
            out.append(ch)
    return "".join(out)


def anchors_of(path: Path, cache: dict[Path, set[str]]) -> set[str]:
    if path in cache:
        return cache[path]
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    for _, line in prose_lines(path.read_text(encoding="utf-8"), keep_code=True):
        match = HEADING.match(line)
        if match:
            slug = github_slug(match.group(2))
            n = counts.get(slug, 0)
            counts[slug] = n + 1
            anchors.add(slug if n == 0 else f"{slug}-{n}")
        anchors.update(m.group(1) for m in HTML_ANCHOR.finditer(line))
    cache[path] = anchors
    return anchors


def is_external(target: str) -> bool:
    return bool(re.match(r"^[a-z][a-z0-9+.-]*:", target, re.IGNORECASE))


def check_relative(
    link: Link, root: Path, cache: dict[Path, set[str]]
) -> Problem | None:
    raw = urllib.parse.unquote(link.target)
    path_part, _, fragment = raw.partition("#")
    path_part = path_part.split("?", 1)[0]
    if path_part == "":
        target = link.source
    elif path_part.startswith("/"):
        target = root / path_part.lstrip("/")
    else:
        target = link.source.parent / path_part
    if not target.exists():
        return Problem(link, "no such file or directory")
    anchored = fragment and target.is_file() and target.suffix == ".md"
    if anchored and fragment.lower() not in {
        a.lower() for a in anchors_of(target, cache)
    }:
        return Problem(link, f"no heading or anchor #{fragment} in {target.name}")
    return None


def check_external(url: str, timeout: float) -> str | None:
    """None when the URL answers below 400; else the reason."""
    headers = {"User-Agent": "link-check/1.0 (+docs CI)"}
    for method in ("HEAD", "GET"):
        request = urllib.request.Request(url, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if response.status < 400:
                    return None
                reason = f"HTTP {response.status}"
        except urllib.error.HTTPError as error:
            reason = f"HTTP {error.code}"
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            reason = str(getattr(error, "reason", error))
    return reason


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("paths", nargs="*", help="Markdown files or directories")
    parser.add_argument(
        "--root", default=".", help="repository root (for links starting with /)"
    )
    parser.add_argument(
        "--external",
        action="store_true",
        help="also fetch http(s) links (warnings only)",
    )
    parser.add_argument(
        "--skip-host",
        action="append",
        default=[],
        help="host to leave out of --external",
    )
    parser.add_argument("--timeout", type=float, default=15.0)
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    paths = [Path(p) for p in (args.paths or [str(root / p) for p in DEFAULT_PATHS])]
    files = list(markdown_files(paths))
    cache: dict[Path, set[str]] = {}
    problems: list[Problem] = []
    external: dict[str, list[Link]] = {}
    count = 0
    for file in files:
        for link in links_in(file):
            count += 1
            if link.target.startswith("mailto:"):
                continue
            if is_external(link.target):
                if link.target.startswith(("http://", "https://")):
                    external.setdefault(link.target, []).append(link)
                continue
            problem = check_relative(link, root, cache)
            if problem:
                problems.append(problem)

    print(
        f"{len(files)} files, {count} links: {len(problems)} broken relative, {len(external)} distinct external"
    )
    for problem in problems:
        print(f"BROKEN {problem}")

    if args.external:
        skip = DEFAULT_SKIP_HOSTS | set(args.skip_host)
        warned = 0
        for url, where in sorted(external.items()):
            host = urllib.parse.urlparse(url).hostname or ""
            if host in skip:
                continue
            reason = check_external(url, args.timeout)
            if reason:
                warned += 1
                first = where[0]
                print(f"WARN {display(first.source)}:{first.line}: {url}: {reason}")
        print(f"external: {warned} unreachable (warnings only)")

    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
