"""P3 candidate-word queue with a fake LLM (no API call).

Content is the API's frozen fixture copy, copied to a tmp dir. The "words" the fake model proposes
are obvious placeholders ("zzplaceholder…", ASCII letters only so the character check passes) or
existing fixture entries copied verbatim (the duplicate case): no Kenyan-language text is written
here.
"""

import json
import shutil
import unicodedata
from pathlib import Path
from typing import Any

import pytest
import yaml

from tamka_ml.candidates.cli import load_config, main
from tamka_ml.candidates.propose import (
    Candidate,
    CandidatesError,
    CandidateTag,
    Filters,
    parse_reply,
    run_filters,
    word_key,
)
from tamka_ml.generate.content import Lexeme, load_tree
from tamka_ml.units.outline import load_config as load_units_config
from tests.test_generate import FIXTURE, FakeMessages

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / "ml" / "configs" / "candidates.v1.yaml"
RUN_ID = "2026-11-24T1200Z-c0ffee"
P = "zzplaceholder"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GITHUB_EVENT_NAME", "CANDIDATES_MODEL", "CANDIDATES_MAX_COST_USD"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def content(tmp_path: Path) -> Path:
    root = tmp_path / "content"
    shutil.copytree(FIXTURE, root)
    return root


def row(
    text: Any,
    gloss: Any = "a placeholder",
    pos: Any = "noun",
    register: Any = "neutral",
    confidence: Any = 0.9,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "text": text,
        "gloss_en": gloss,
        "pos": pos,
        "register": register,
        "confidence": confidence,
        **extra,
    }


def reply(rows: list[Any]) -> str:
    return json.dumps({"candidates": rows}, ensure_ascii=False)


def verified_text(content: Path, lang: str) -> str:
    """An existing verified word of the fixture, verbatim (the duplicate case)."""
    tree = load_tree(content)
    return next(x.text for x in tree.verified(lang))


def cli(content: Path, tmp_path: Path, fake: FakeMessages, *extra: str, lang: str = "sw") -> int:
    return main(
        [
            "--lang",
            lang,
            "--topic",
            "greetings",
            "--content",
            str(content),
            "--records",
            str(tmp_path / "records"),
            "--cache-dir",
            str(tmp_path / "cache"),
            "--run-id",
            RUN_ID,
            *extra,
        ],
        client=SimpleClient(fake),
    )


class SimpleClient:
    def __init__(self, fake: FakeMessages) -> None:
        self.messages = fake


def lexicon(content: Path, lang: str) -> list[dict[str, Any]]:
    text = (content / "lexicon" / f"{lang}.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def record(tmp_path: Path) -> list[dict[str, Any]]:
    text = (tmp_path / "records" / f"{RUN_ID}.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


# ───────────── the CLI end to end ─────────────


def test_a_batch_lands_as_pending_candidates_with_provenance(content: Path, tmp_path: Path) -> None:
    before = (content / "lexicon" / "sw.jsonl").read_text(encoding="utf-8")
    dup = verified_text(content, "sw")
    nfd = unicodedata.normalize("NFD", f"{P}ĩ")  # NFD in, NFC out; but ĩ isn't sw: dropped
    fake = FakeMessages(
        reply(
            [
                row(f"  {P}one  ", "first placeholder", confidence=0.95),
                row(f"{P} two", "second placeholder", pos="phrase", register="informal"),
                row(dup.upper(), "an existing word"),  # duplicate of the lexicon, any case
                row(f"{P.upper()}ONE", "again"),  # duplicate within the batch
                row(nfd, "bad characters"),
                row(f"{P}1", "digits"),
                row("hello", "hello"),  # its own gloss
                row(f"{P}three", None),  # malformed: no gloss
                row(f"{P}four", pos="adverb"),  # malformed: unknown pos
                row(f"{P}five", source="me"),  # malformed: extra key
                row("a b c d e", "five words"),  # too long
                row("   "),  # empty
            ]
        )
    )
    assert cli(content, tmp_path, fake) == 0

    # The request: the default cheap model, the topic, grounding and the exclusion list.
    (request,) = fake.requests
    assert request["model"] == "claude-haiku-5-5"
    assert request["output_config"] == {"effort": "low"}
    prompt = request["messages"][0]["content"]
    assert '"greetings"' in prompt and "Kiswahili" in prompt
    assert f"- {dup}" in prompt  # excluded
    assert f"“{dup}” = " in prompt  # a verified example

    # Two candidates land as pending_review lexemes; the file's earlier bytes are untouched.
    after = (content / "lexicon" / "sw.jsonl").read_text(encoding="utf-8")
    assert after.startswith(before)
    new = lexicon(content, "sw")[-2:]
    assert [x["id"] for x in new] == [f"sw.{P}one", f"sw.{P}_two"]
    first = new[0]
    assert first["text"] == f"{P}one"  # whitespace cleaned, NFC
    assert (first["trust"], first["sources"], first["dialect"]) == (
        "pending_review",
        ["ai-candidate"],
        "standard",
    )
    assert "reviewed_by" not in first
    assert "TODO(native reviewer)" in first["notes"]
    prov = first["provenance"]
    assert prov["source"] == "ai-candidate" and prov["model"] == "claude-haiku-5-5"
    assert (prov["topic"], prov["run_id"], prov["confidence"]) == ("greetings", RUN_ID, 0.95)
    assert len(prov["prompt_template_sha256"]) == 64 and prov["created"]
    assert "needs_lead" not in prov
    assert new[1]["register"] == "informal" and new[1]["pos"] == "phrase"

    # Each new word has a line in the topic file, with the batch topic (docs/07 → Topics).
    topics = yaml.safe_load((content / "topics" / "sw.yaml").read_text(encoding="utf-8"))
    assert topics["lang"] == "sw"
    assert {k: v for k, v in topics["words"].items() if P in k} == {
        f"sw.{P}one": "greetings",
        f"sw.{P}_two": "greetings",
    }
    assert "topic of the candidate batch" in (content / "topics" / "sw.yaml").read_text("utf-8")

    # The run record: every candidate, its tags, the cost and the tokens.
    run, *rows = record(tmp_path)
    assert (run["kind"], run["accepted"], run["rejected"], run["proposed"]) == ("run", 2, 10, 12)
    assert run["proposer"]["model"] == "claude-haiku-5-5"
    assert run["proposer"]["usage"] == {"input_tokens": 900, "output_tokens": 300}
    assert run["proposer"]["cost"]["spent_usd"] == pytest.approx((900 * 0.10 + 300 * 0.50) / 1e6)
    assert run["proposer"]["cost"]["cap_usd"] == 0.5
    assert run["prompt_shows"]["excluded"] >= run["prompt_shows"]["examples"] > 0
    tags = [r["reason_tags"] for r in rows]
    assert tags == [
        [],
        [],
        ["duplicate"],
        ["duplicate"],
        ["bad_characters"],
        ["bad_characters"],
        ["same_as_gloss"],
        ["malformed_draft"],
        ["malformed_draft"],
        ["malformed_draft"],
        ["too_long"],
        ["empty"],
    ]
    assert rows[3]["rejections"][0]["message"] == "duplicates candidate 0 of this batch"
    assert rows[0]["lexeme_id"] == f"sw.{P}one" and rows[2]["lexeme_id"] is None


def test_nandi_candidates_need_a_lead(content: Path, tmp_path: Path) -> None:
    fake = FakeMessages(reply([row(f"{P}one")]))
    assert cli(content, tmp_path, fake, lang="kln-nandi") == 0
    (entry,) = lexicon(content, "kln-nandi")[-1:]
    assert entry["provenance"]["needs_lead"] is True
    assert entry["dialect"] == "nandi" and entry["id"] == f"kln-nandi.{P}one"
    assert "Nandi" in fake.requests[0]["messages"][0]["content"]
    assert record(tmp_path)[0]["needs_lead"] is True


def test_over_the_limit_and_id_collisions(content: Path, tmp_path: Path) -> None:
    fake = FakeMessages(reply([row(f"{P} a"), row(f"{P}'a"), row(f"{P}b")]))
    assert cli(content, tmp_path, fake, "--max", "2") == 0
    new = lexicon(content, "sw")[-2:]
    # Same slug, different words: the second id gets _2.
    assert [x["id"] for x in new] == [f"sw.{P}_a", f"sw.{P}_a_2"]
    rows = record(tmp_path)[1:]
    assert rows[2]["reason_tags"] == ["over_limit"]


def test_dry_run_writes_nothing_and_the_cache_makes_a_rerun_free(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = (content / "lexicon" / "sw.jsonl").read_text(encoding="utf-8")
    fake = FakeMessages(reply([row(f"{P}one")]))
    assert cli(content, tmp_path, fake, "--dry-run") == 0
    assert cli(content, tmp_path, fake, "--dry-run") == 0
    assert len(fake.requests) == 1  # the second run was a cache hit
    assert (content / "lexicon" / "sw.jsonl").read_text(encoding="utf-8") == before
    assert not (tmp_path / "records").exists()
    assert not (content / "topics" / "sw.yaml").exists()
    out = capsys.readouterr().out
    assert "dry run: nothing written (1 lines would go to" in out and "1 cache hits" in out


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--lang", "sheng"], "paused"),
        (["--lang", "en-KE"], "paused"),
        (["--lang", "ki"], "refused"),
        (["--lang", "xx"], "--lang must be one of"),
        (["--topic", "weather"], "--topic must be one of"),
        (["--max", "31"], "between 1 and 30"),
        (["--max", "0"], "between 1 and 30"),
    ],
)
def test_refused_requests(
    content: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    args: list[str],
    message: str,
) -> None:
    fake = FakeMessages(reply([]))
    opts = {"--lang": "sw", "--topic": "greetings"} | dict(zip(args[::2], args[1::2], strict=True))
    argv = [*(x for kv in opts.items() for x in kv), "--content", str(content)]
    argv += ["--cache-dir", str(tmp_path / "c")]
    assert main(argv, client=SimpleClient(fake)) == 2
    assert message in capsys.readouterr().err
    assert fake.requests == []


def test_never_on_pull_request_and_never_an_unpriced_model(
    content: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeMessages(reply([row(f"{P}one")]))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    assert cli(content, tmp_path, fake) == 2
    monkeypatch.delenv("GITHUB_EVENT_NAME")
    monkeypatch.setenv("CANDIDATES_MODEL", "claude-unpriced")
    assert cli(content, tmp_path, fake) == 2
    monkeypatch.setenv("CANDIDATES_MODEL", "claude-sonnet-5-5")  # priced: allowed
    assert cli(content, tmp_path, fake) == 0
    assert fake.requests[0]["model"] == "claude-sonnet-5-5"


def test_the_cost_cap_stops_a_call_before_it_is_made(content: Path, tmp_path: Path) -> None:
    fake = FakeMessages(reply([row(f"{P}one")]))
    assert cli(content, tmp_path, fake, "--max-cost", "0.0001") == 2
    assert fake.requests == []


def test_a_bad_reply_writes_nothing(content: Path, tmp_path: Path) -> None:
    replies = (("not json", "end_turn"), (reply([]), "refusal"), ("{}", "end_turn"))
    for i, (text, stop) in enumerate(replies):
        fake = FakeMessages(text, stop=stop)
        assert cli(content, tmp_path, fake, "--cache-dir", str(tmp_path / f"cache{i}")) == 2
    assert not (tmp_path / "records").exists()


def test_a_run_id_is_used_once(content: Path, tmp_path: Path) -> None:
    fake = FakeMessages(reply([row(f"{P}one")]))
    assert cli(content, tmp_path, fake) == 0
    assert cli(content, tmp_path, fake) == 2


# ───────────── units ─────────────


def test_parse_reply_is_strict() -> None:
    with pytest.raises(CandidatesError, match="no JSON object"):
        parse_reply("no json here")
    with pytest.raises(CandidatesError, match=r'not \{"candidates"'):
        parse_reply('{"candidates": [], "note": "extra"}')
    with pytest.raises(CandidatesError, match="not a list"):
        parse_reply('{"candidates": {}}')
    fenced = "```json\n" + reply([row(P, confidence=True), "x"]) + "\n```"
    first, second = parse_reply(fenced)
    assert first.tags == ["malformed_draft"] and first.confidence is None  # a bool isn't 0-1
    assert second.tags == ["malformed_draft"]
    (ok,) = parse_reply(reply([row(P, confidence=1)]))
    assert ok.accepted and ok.confidence == 1.0


def test_duplicates_ignore_case_punctuation_and_normalisation() -> None:
    nfc = unicodedata.normalize("NFC", f"{P}ĩ")
    assert word_key(unicodedata.normalize("NFD", f"{P}ĩ?")) == word_key(nfc.upper())
    assert word_key(f"{P}i") != word_key(nfc)  # diacritics count (rule 3)
    existing = [Lexeme("sw.x", "sw", f"{P}!", "x", "rejected")]  # rejected words count too
    c = Candidate(raw={}, text=P, gloss_en="g")
    run_filters([c], lang="sw", existing=existing, limit=30, filters=Filters())
    assert c.tags == [CandidateTag.DUPLICATE.value]


def test_the_shipped_config_matches_the_owner_brief() -> None:
    config = load_config(CONFIG)
    assert config["max_per_batch"] == 30
    assert set(config["languages"]) == {"sw", "kln-nandi"}
    assert config["languages"]["kln-nandi"]["needs_lead"] is True
    assert {"sheng", "en-KE"} <= set(config["refuse"])
    # The topics are the unit outline's 16, in order (six added 2026-11-24), and the Candidates
    # workflow offers exactly these.
    outline = load_units_config(CONFIG.parent / config["units_config"])
    assert list(config["topics"]) == list(outline.topics)
    assert list(config["topics"])[10:] == ["body", "animals", "nature", "home", "describing",
                                           "actions"]  # fmt: skip
    workflow = yaml.safe_load(
        (REPO / ".github" / "workflows" / "candidates.yml").read_text("utf-8")
    )
    choices = workflow[True]["workflow_dispatch"]["inputs"]["topic"]["options"]  # `on:` is True
    assert choices == list(config["topics"])
    proposer = config["proposer"]
    assert proposer["default_model"] == "claude-haiku-5-5"
    assert proposer["prices_per_mtok"]["claude-haiku-5-5"] == {"input": 0.10, "output": 0.50}
    assert proposer["max_cost_usd"] == 0.5
