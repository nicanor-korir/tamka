"""scripts/check_links.py (M7-05): relative links in the README and docs resolve."""

from __future__ import annotations

from pathlib import Path

import pytest
from check_links import github_slug, links_in, main
from conftest import REPO_ROOT


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("heading", "slug"),
    [
        (
            "2. Licence register (keep up to date; CLAUDE.md rule 6)",
            "2-licence-register-keep-up-to-date-claudemd-rule-6",
        ),
        (
            "Word-knowledge probe (P6; `ml/tamka_ml/evals/probe.py`)",
            "word-knowledge-probe-p6-mltamka_mlevalsprobepy",
        ),
        ("Listening results (owner, 2026-11-24)", "listening-results-owner-2026-11-24"),
        ("1. Check the server 🖥️", "1-check-the-server-"),
        ("Gĩkũyũ → Kiswahili", "gĩkũyũ--kiswahili"),
        ("A [link](x.md) and **bold**", "a-link-and-bold"),
    ],
)
def test_github_slug(heading: str, slug: str) -> None:
    assert github_slug(heading) == slug


def test_links_markdown_html_and_reference_but_not_code(tmp_path: Path) -> None:
    doc = write(
        tmp_path / "a.md",
        "See [b](b.md#top) and ![img](img/x.png 'title').\n"
        '<picture><source srcset="dark.webp 1x, dark@2x.webp 2x"><img src="light.webp" alt=""></picture>\n'
        "[ref]: <c.md>\n"
        "Inline `[not](a-link.md)` is code.\n"
        "```\n[also](not-a-link.md)\n```\n",
    )
    assert [link.target for link in links_in(doc)] == [
        "b.md#top",
        "img/x.png",
        "dark.webp",
        "dark@2x.webp",
        "light.webp",
        "c.md",
    ]


def test_broken_relative_links_fail_and_good_ones_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        tmp_path / "docs" / "b.md",
        '# Top\n\n## Two words\n\n## Two words\n\n<a id="custom"></a>\n',
    )
    write(tmp_path / "img" / "x.png", "")
    good = write(
        tmp_path / "README.md",
        "[b](docs/b.md) [h](docs/b.md#two-words) [dup](docs/b.md#two-words-1) [id](docs/b.md#custom)\n"
        "[root](/img/x.png) [dir](docs/) [self](#readme) [ext](https://example.com) [mail](mailto:a@b.c)\n\n# README\n",
    )
    assert main([str(good), "--root", str(tmp_path)]) == 0

    bad = write(
        tmp_path / "BAD.md", "[gone](docs/missing.md) [anchor](docs/b.md#nope)\n"
    )
    assert main([str(bad), "--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "docs/missing.md: no such file or directory" in out
    assert "no heading or anchor #nope in b.md" in out


def test_external_links_are_listed_not_fetched_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_network(*_: object, **__: object) -> None:
        raise AssertionError("fetched without --external")

    monkeypatch.setattr("check_links.check_external", no_network)
    doc = write(tmp_path / "a.md", "[x](https://example.com/page)\n")
    assert main([str(doc), "--root", str(tmp_path)]) == 0


def test_external_failures_are_warnings_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("check_links.check_external", lambda url, timeout: "HTTP 404")
    doc = write(
        tmp_path / "a.md",
        "[x](https://example.com/gone) [private](https://claude.ai/artifact/abc)\n",
    )
    assert main([str(doc), "--root", str(tmp_path), "--external"]) == 0
    out = capsys.readouterr().out
    assert "WARN" in out and "example.com/gone: HTTP 404" in out
    assert "claude.ai" not in out.split("distinct external")[1]


def test_the_repository_readme_and_docs_have_no_broken_relative_links() -> None:
    assert main(["--root", str(REPO_ROOT)]) == 0
