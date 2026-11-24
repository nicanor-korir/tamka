"""M6-02 llm-fewshot-rag with a fake client: cost cap, disk cache, PR guard, refusals, retrieval."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tamka_ml.evals.run import build_system, load_config
from tamka_ml.evals.sets import EvalLine
from tamka_ml.evals.systems.dictionary import load_lexicon
from tamka_ml.evals.systems.llm import CostCapExceeded, LlmConfigError, LlmFewshotRag, Price

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / "ml" / "configs" / "eval.v1.yaml"
LEXICON = load_lexicon(REPO / "content" / "lexicon")
TEMPLATE = (REPO / "ml" / "configs" / "prompts" / "llm-fewshot-rag.v1.txt").read_text("utf-8")
PRICES = {"claude-opus-5-5": Price(4.0, 20.0)}


@pytest.fixture(autouse=True)
def _not_a_pull_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """CI sets GITHUB_EVENT_NAME=pull_request on PR runs, which (rightly) blocks the LLM system.
    These tests are about the system itself; test_guards sets the variable when it needs it."""
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)


class FakeMessages:
    def __init__(self, replies: list[tuple[str, str]]) -> None:
        self.replies = replies
        self.requests: list[dict[str, Any]] = []

    def create(self, **request: Any) -> SimpleNamespace:
        self.requests.append(request)
        text, stop = self.replies[min(len(self.requests), len(self.replies)) - 1]
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text=text),
            ],
            stop_reason=stop,
            model=request["model"],
            usage=SimpleNamespace(input_tokens=400, output_tokens=60, cache_read_input_tokens=0),
        )


def system(
    tmp_path: Path, replies: list[tuple[str, str]], cap: float = 2.0
) -> tuple[LlmFewshotRag, FakeMessages]:
    fake = FakeMessages(replies)
    llm = LlmFewshotRag(
        model="claude-opus-5-5",
        template=TEMPLATE,
        lexicon=LEXICON,
        prices=PRICES,
        cache_dir=tmp_path / "cache",
        max_cost_usd=cap,
        client=SimpleNamespace(messages=fake),
    )
    return llm, fake


def line(
    src: str = "Thank you very much", src_lang: str = "en", tgt: str = "sw", i: str = "a"
) -> EvalLine:
    return EvalLine(i, src_lang, tgt, src, ("x",), "test", "CC-BY-SA-4.0")


def test_prompt_grounds_in_the_verified_lexicon(tmp_path: Path) -> None:
    llm, _ = system(tmp_path, [("Asante sana", "end_turn")])
    prompt = llm.prompt(line())
    assert "English: Thank you very much" in prompt
    assert "Kiswahili “Asante sana” = English “thank you very much”" in prompt
    pivot = llm.prompt(line("Habari", "sw", "kln-nandi"))
    assert "Kiswahili “Habari”" in pivot and "Nandi (Kalenjin) “Chamgei”" in pivot


def test_request_has_no_temperature_and_records_cost(tmp_path: Path) -> None:
    llm, fake = system(tmp_path, [("“Asante sana”\nNote: formal", "end_turn")])
    assert llm.translate([line()]) == ["Asante sana"]
    (request,) = fake.requests
    assert "temperature" not in request and "fallbacks" not in request
    assert request["output_config"] == {"effort": "low"}
    info = llm.describe()
    assert info["cost"]["api_calls"] == 1
    assert info["cost"]["spent_usd"] == pytest.approx((400 * 4 + 60 * 20) / 1e6)
    assert info["fallbacks"] is None and len(info["prompt_template_sha256"]) == 64


def test_disk_cache_makes_reruns_free(tmp_path: Path) -> None:
    first, _ = system(tmp_path, [("Asante sana", "end_turn")])
    first.translate([line()])
    again, fake2 = system(tmp_path, [("something else", "end_turn")])
    assert again.translate([line()]) == ["Asante sana"]
    assert fake2.requests == []
    assert again.describe()["cost"] == {
        "cap_usd": 2.0,
        "spent_usd": 0.0,
        "api_calls": 0,
        "cache_hits": 1,
        "usage": {},
    }
    (cached,) = (tmp_path / "cache").iterdir()
    assert "ANTHROPIC" not in cached.read_text(encoding="utf-8")


def test_a_different_template_misses_the_cache(tmp_path: Path) -> None:
    first, _ = system(tmp_path, [("Asante sana", "end_turn")])
    first.translate([line()])
    changed, fake = system(tmp_path, [("Asante", "end_turn")])
    changed.template = TEMPLATE + "\n"
    changed.template_sha = "0" * 64
    changed.translate([line()])
    assert len(fake.requests) == 1


def test_cost_cap_aborts_before_overspending(tmp_path: Path) -> None:
    # Worst case per call ≈ $0.043 (≈500 input + 2048 output tokens); each call really costs
    # ≈ $0.003. With a $0.045 cap the first call fits and the second's worst case does not.
    llm, fake = system(tmp_path, [("Asante", "end_turn")], cap=0.045)
    with pytest.raises(CostCapExceeded, match="cap"):
        llm.translate([line(i="a"), line("Goodbye", i="b"), line("Good morning", i="c")])
    assert len(fake.requests) == 1
    assert llm.ledger.spent_usd <= 0.045


def test_refusals_become_empty_outputs_and_are_counted(tmp_path: Path) -> None:
    llm, _ = system(tmp_path, [("", "refusal")])
    assert llm.translate([line()]) == [""]
    assert llm.describe()["refusals"] == 1


def test_guards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    kwargs: dict[str, Any] = {
        "template": TEMPLATE,
        "lexicon": LEXICON,
        "prices": PRICES,
        "cache_dir": tmp_path,
        "max_cost_usd": 2.0,
    }
    with pytest.raises(LlmConfigError, match="LLM_MODEL"):
        LlmFewshotRag(model="", **kwargs)
    with pytest.raises(LlmConfigError, match="no price"):
        LlmFewshotRag(model="claude-unknown", **kwargs)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    with pytest.raises(LlmConfigError, match="pull_request"):
        LlmFewshotRag(model="claude-opus-5-5", **kwargs)


def test_config_builds_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_MODEL", "claude-opus-5-5")
    monkeypatch.setenv("EVAL_MAX_COST_USD", "0.5")
    config = load_config(CONFIG)
    llm = build_system("llm-fewshot-rag", config["systems"]["llm-fewshot-rag"], CONFIG.parent, 13)
    info = llm.describe()
    assert info["model"] == "claude-opus-5-5" and info["cost"]["cap_usd"] == 0.5
    assert json.dumps(info).find("sk-ant") == -1


def test_kalenjin_is_prompted_with_verified_nandi_examples(tmp_path: Path) -> None:
    """P6: the public-heldout target is `kln` (Kalenjin, dialect not recorded). Without a fallback
    there is no kln lexicon and the pair is unsupported; with it, retrieval reads the verified
    Nandi lexicon and the prompt names the target "Kalenjin"."""
    llm, _ = system(tmp_path, [("x", "end_turn")])
    assert not llm.supports("sw", "kln")
    llm.fallbacks = {"kln": "kln-nandi"}
    assert llm.supports("sw", "kln")
    prompt = llm.prompt(line("Habari", "sw", "kln"))
    assert "into Kalenjin" in prompt and "Nandi (Kalenjin) “Chamgei”" in prompt
    assert llm.describe()["lang_fallbacks"] == {"kln": "kln-nandi"}


def test_config_runs_the_llm_on_smoke_only_with_the_kalenjin_fallback() -> None:
    spec = load_config(CONFIG)["systems"]["llm-fewshot-rag"]
    assert spec["splits"] == ["smoke"] and spec["lang_fallbacks"] == {"kln": "kln-nandi"}
