"""P6 word-knowledge probe: deterministic scoring (table-driven), the prompt never shows the
gloss, cost cap, cache, abstentions, owner labels and the record, with a fake LLM (no API call).

Glosses and answers in the scoring table are English; the words probed in the CLI tests are the
API's frozen fixture lexicon, and the fake model's answers are made up for the test.
"""

import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tamka_ml.evals.probe import KIND, load_config, main, prompt, words
from tamka_ml.evals.probe_score import Verdict, first_line, is_abstention, score, senses
from tamka_ml.generate.content import Lexeme, load_tree
from tests.test_generate import FIXTURE

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / "ml" / "configs" / "probe.v1.yaml"
RUN_ID = "probe-2026-11-24T1200Z-c0ffee"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GITHUB_EVENT_NAME", "PROBE_MODEL", "PROBE_MAX_COST_USD"):
        monkeypatch.delenv(name, raising=False)


# ───────────── scoring ─────────────

CASES = [
    # (answer, verified gloss, verdict, rule)
    ("hello", "hello", Verdict.CORRECT, "match"),
    ("Hello!", "news; hello (greeting)", Verdict.CORRECT, "match"),
    ("news", "news; hello (greeting)", Verdict.CORRECT, "match"),
    ("goodbye", "bye bye, goodbye", Verdict.CORRECT, "match"),
    ("good-bye", "goodbye", Verdict.CORRECT, "match"),  # "good bye" = "goodbye" without spaces
    ("to eat", "eat", Verdict.CORRECT, "match"),  # stop words: a, an, the, to
    ("thanks", "thank", Verdict.CORRECT, "match"),  # plural rule
    ("a hello there", "hello", Verdict.CORRECT, "match"),  # one extra word is fine
    ("how are you", "How are you doing?", Verdict.CORRECT, "match"),  # recall 3/4 = 0.75
    ("drinking water", "water", Verdict.CORRECT, "match"),
    ("“hello”", "hello", Verdict.CORRECT, "match"),  # quotes are dropped by first_line
    ("hello; goodbye; thanks; yes", "hello", Verdict.PARTIAL, "hedged"),  # > 3 senses
    ("thank you very much", "thank you", Verdict.CORRECT, "match"),  # 2 extra words
    ("thank", "thank you", Verdict.PARTIAL, "overlap"),  # 1 of 2 words
    ("a greeting used to say hello to someone", "hello", Verdict.PARTIAL, "overlap"),
    ("goodbye", "hello", Verdict.WRONG, "no_match"),
    ("market", "price; how much", Verdict.WRONG, "no_match"),
    ("I don't know", "hello", Verdict.ABSTAINED, "abstained"),
    (f"I don{chr(0x2019)}t know this word.", "hello", Verdict.ABSTAINED, "abstained"),  # curly
    ("Unknown", "hello", Verdict.ABSTAINED, "abstained"),
    ("not sure", "hello", Verdict.ABSTAINED, "abstained"),
    ("", "hello", Verdict.ABSTAINED, "abstained"),
    ("...", "hello", Verdict.ABSTAINED, "abstained"),
]


@pytest.mark.parametrize(("answer", "gloss", "verdict", "rule"), CASES)
def test_scoring_table(answer: str, gloss: str, verdict: Verdict, rule: str) -> None:
    result = score(first_line(answer), gloss)
    assert (result.verdict, result.rule) == (verdict, rule), result.explanation
    assert result.explanation  # every verdict says why


def test_refusal_and_truncation_are_abstentions_with_their_own_rule() -> None:
    assert score("", "hello", stop_reason="refusal").rule == "refusal"
    assert score("", "hello", stop_reason="max_tokens").rule == "truncated"
    assert score("hello", "hello", stop_reason="max_tokens").verdict == Verdict.CORRECT


def test_senses_and_explanations() -> None:
    assert senses("news; hello (greeting)") == [("new",), ("hello",)]
    assert senses("to go, or to leave / depart") == [("go",), ("leave",), ("depart",)]
    assert senses("the") == [("the",)]  # a sense of stop words only keeps them
    assert is_abstention("N/A") and not is_abstention("no")
    result = score("how are you", "How are you doing?")
    assert result.recall == 0.75 and result.gloss_sense == "how are you doing"
    assert "recall 0.75" in result.explanation
    assert score("hello", "hello").as_dict()["verdict"] == "correct"


def test_scoring_is_deterministic_and_nfc() -> None:
    composed, decomposed = "café", "café"
    assert score(composed, decomposed).verdict == Verdict.CORRECT
    assert score("hello", "hello") == score("hello", "hello")


# ───────────── prompt ─────────────


def test_the_prompt_never_shows_the_gloss() -> None:
    template = (REPO / "ml" / "configs" / "prompts" / "probe.v1.txt").read_text("utf-8")
    tree = load_tree(FIXTURE)
    probed = words(tree, ["sw", "kln-nandi"])
    assert probed and all(x.trust == "verified" for x in probed)
    for x in probed:
        text = prompt(template, x)
        assert f": {x.text}\n" in text and "I don't know" in text
        for sense in re.split(r"[;,]", x.gloss_en):
            sense = sense.strip()
            if len(sense) > 3 and sense.casefold() not in x.text.casefold():
                assert sense not in text, (x.id, sense)
    nandi = Lexeme("kln-nandi.x", "kln-nandi", "zzplaceholder", "a gloss", "verified")
    assert "Nandi (Kalenjin): zzplaceholder" in prompt(template, nandi)


def test_config_uses_the_candidates_model_and_the_owner_cap() -> None:
    config = load_config(CONFIG)
    assert config["default_model"] == "claude-haiku-5-5"
    assert config["max_cost_usd"] == 0.50
    assert config["languages"] == ["sw", "kln-nandi"]


# ───────────── CLI with a fake model ─────────────


class FakeProbe:
    """Answers by word: the verified gloss for Kiswahili, "I don't know" for Nandi, unless told
    otherwise in `table`."""

    def __init__(self, glosses: dict[str, str], table: dict[str, tuple[str, str]] | None = None):
        self.glosses, self.table = glosses, table or {}
        self.requests: list[dict[str, Any]] = []

    def create(self, **request: Any) -> SimpleNamespace:
        self.requests.append(request)
        content = request["messages"][0]["content"]
        match = re.search(r"^(Kiswahili|Nandi \(Kalenjin\)): (.+)$", content, re.MULTILINE)
        assert match, content
        word = match.group(2)
        text, stop = self.table.get(word, ("", ""))
        if not stop:
            text = self.glosses[word] if match.group(1) == "Kiswahili" else "I don't know"
            stop = "end_turn"
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=text)],
            stop_reason=stop,
            model=request["model"],
            usage=SimpleNamespace(input_tokens=80, output_tokens=20, cache_read_input_tokens=0),
        )


@pytest.fixture
def content(tmp_path: Path) -> Path:
    root = tmp_path / "content"
    shutil.copytree(FIXTURE, root)
    return root


def glosses(content: Path) -> dict[str, str]:
    tree = load_tree(content)
    return {x.text: x.gloss_en for x in words(tree, ["sw", "kln-nandi"])}


def candidate_records(tmp_path: Path) -> Path:
    root = tmp_path / "candidates"
    root.mkdir()
    for run_id, lang, proposed, minute in (("r2", "kln-nandi", 0, 16), ("r1", "sw", 27, 14)):
        meta = {
            "run_id": run_id,
            "created_at": f"2026-11-24T13:{minute}:00+00:00",
            "lang": lang,
            "topic": "greetings",
            "max": 30,
            "proposer": {"model": "claude-haiku-5-5"},
            "proposed": proposed,
            "accepted": proposed,
        }
        (root / f"{run_id}.jsonl").write_text(json.dumps(meta) + "\n", encoding="utf-8")
    return root


def cli(content: Path, tmp_path: Path, fake: FakeProbe, *extra: str, cache: str = "cache") -> int:
    return main(
        [
            "--config",
            str(CONFIG),
            "--content",
            str(content),
            "--out",
            str(tmp_path / "results"),
            "--labels",
            str(tmp_path / "labels"),
            "--candidates",
            str(tmp_path / "candidates"),
            "--cache-dir",
            str(tmp_path / cache),
            "--run-id",
            RUN_ID,
            *extra,
        ],
        client=SimpleNamespace(messages=fake),
    )


def read(tmp_path: Path, run_id: str = RUN_ID) -> dict[str, Any]:
    record: dict[str, Any] = json.loads(
        (tmp_path / "results" / f"{run_id}.json").read_text("utf-8")
    )
    return record


def test_a_run_writes_an_immutable_record(content: Path, tmp_path: Path) -> None:
    candidate_records(tmp_path)
    fake = FakeProbe(glosses(content))
    assert cli(content, tmp_path, fake) == 0
    record = read(tmp_path)
    assert record["kind"] == KIND and record["run_id"] == RUN_ID
    assert record["model"] == "claude-haiku-5-5"
    sw, nandi = record["summary"]["sw"], record["summary"]["kln-nandi"]
    assert sw["n"] == len(fake.requests) - nandi["n"] and sw["correct"] == sw["n"]
    assert nandi["abstained"] == nandi["n"] > 0
    assert all(r["messages"][0]["content"].count("\n") <= 5 for r in fake.requests)
    word = record["words"][0]
    assert {"lexeme_id", "text", "gloss_en", "answer", "raw", "verdict", "auto"} <= set(word)
    assert word["auto"]["explanation"]
    # The P3 abstention finding travels with the record, oldest first.
    assert [(r["lang"], r["proposed"]) for r in record["candidate_runs"]] == [
        ("sw", 27),
        ("kln-nandi", 0),
    ]
    assert (
        (tmp_path / "results" / f"{RUN_ID}.md")
        .read_text("utf-8")
        .startswith(f"# Word-knowledge probe {RUN_ID}")
    )
    # Immutable: the same run id is refused, and nothing is called again.
    calls = len(fake.requests)
    assert cli(content, tmp_path, fake) == 2
    assert len(fake.requests) == calls


def test_reruns_are_served_from_the_cache(content: Path, tmp_path: Path) -> None:
    fake = FakeProbe(glosses(content))
    assert cli(content, tmp_path, fake) == 0
    calls = len(fake.requests)
    assert cli(content, tmp_path, fake, "--run-id", "probe-2026-11-24T1300Z-c0ffee") == 0
    assert len(fake.requests) == calls  # every answer came from the cache
    cost = read(tmp_path, "probe-2026-11-24T1300Z-c0ffee")["cost"]
    assert cost["api_calls"] == 0 and cost["cache_hits"] == calls and cost["spent_usd"] == 0


def test_the_cost_cap_stops_the_run_and_writes_nothing(content: Path, tmp_path: Path) -> None:
    fake = FakeProbe(glosses(content))
    # Each call's worst case is ~1024 output tokens at $0.50/M ≈ $0.00053 and a fake call costs
    # $0.000018, so a $0.0008 cap stops the 28-word run after about 15 calls.
    assert cli(content, tmp_path, fake, "--max-cost", "0.0008") == 2
    assert 0 < len(fake.requests) < 28
    assert not (tmp_path / "results").exists()


def test_dry_run_makes_no_call_and_writes_nothing(
    content: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeProbe(glosses(content))
    assert cli(content, tmp_path, fake, "--dry-run") == 0
    assert fake.requests == [] and not (tmp_path / "results").exists()
    out = capsys.readouterr().out
    assert "no API call made" in out and "worst case $" in out


def test_never_on_pull_request(
    content: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    fake = FakeProbe(glosses(content))
    assert cli(content, tmp_path, fake) == 2
    assert fake.requests == []


def test_refusals_ids_and_languages(content: Path, tmp_path: Path) -> None:
    fake = FakeProbe(glosses(content))
    assert cli(content, tmp_path, fake, "--lang", "ki") == 2  # no verified Gĩkũyũ to probe
    assert cli(content, tmp_path, fake, "--run-id", "2026-11-24T1200Z-c0ffee") == 2
    assert fake.requests == []
    assert cli(content, tmp_path, fake, "--lang", "kln-nandi") == 0
    assert set(read(tmp_path)["summary"]) == {"kln-nandi"}


def test_refusals_and_truncations_are_counted(content: Path, tmp_path: Path) -> None:
    sw = [x.text for x in words(load_tree(content), ["sw"])]
    table = {sw[0]: ("", "refusal"), sw[1]: ("", "max_tokens")}
    fake = FakeProbe(glosses(content), table)
    assert cli(content, tmp_path, fake, "--lang", "sw") == 0
    s = read(tmp_path)["summary"]["sw"]
    assert (s["refusals"], s["truncated"]) == (1, 1) and s["abstained"] == 2
    assert s["correct"] + s["partial"] + s["wrong"] + s["abstained"] == s["n"]


def test_owner_labels_overrule_a_verdict_for_that_exact_answer(
    content: Path, tmp_path: Path
) -> None:
    first = words(load_tree(content), ["sw"])[0]
    fake = FakeProbe(glosses(content), {first.text: ("zzplaceholder meaning", "end_turn")})
    labels = tmp_path / "labels"
    labels.mkdir()
    lexeme_id = first.id
    (labels / "2026-11-24-owner.jsonl").write_text(
        json.dumps(
            {
                "lexeme_id": lexeme_id,
                "answer": "zzplaceholder  meaning",  # whitespace-insensitive
                "verdict": "partial",
                "source": "owner",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    assert cli(content, tmp_path, fake, "--lang", "sw") == 0
    row = next(w for w in read(tmp_path)["words"] if w["lexeme_id"] == lexeme_id)
    assert row["verdict"] == "partial" and row["verdict_source"] == "label"
    assert row["auto"]["verdict"] == "wrong" and row["label"]["source"] == "owner"
    assert read(tmp_path)["summary"]["sw"]["labelled"] == 1


def test_bad_labels_are_refused(content: Path, tmp_path: Path) -> None:
    labels = tmp_path / "labels"
    labels.mkdir()
    (labels / "x.jsonl").write_text('{"lexeme_id": "sw.x", "verdict": "great"}\n', "utf-8")
    fake = FakeProbe(glosses(content))
    assert cli(content, tmp_path, fake) == 2
    assert fake.requests == []
