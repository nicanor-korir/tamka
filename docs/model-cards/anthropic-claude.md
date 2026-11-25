# Model card: Claude (Anthropic API)

| | |
| --- | --- |
| Models | **Claude Haiku 5.5** (`claude-haiku-5-5`): candidate words (`CANDIDATES_MODEL`), the word-knowledge probe (`PROBE_MODEL`), the public held-out eval run. **`LLM_MODEL`** (a repository variable; Claude Opus 5.5, `claude-opus-5-5`, in every run so far): exercise drafts (M8-01/M8-06) and the eval harness's nightly `llm-fewshot-rag` system |
| Access | Anthropic API, called from `ml/` only (`CachedLlm` in `tamka_ml.evals.systems.llm`), never from the web app or the API |
| Fine-tuned by Tamka | No |
| Licence | Commercial API terms ([licence register](../06-ML-AND-EVALS.md#2-licence-register-keep-up-to-date-claudemd-rule-6)) |
| Reaches learners | Only after native review: everything it writes is `pending_review` |

## What Tamka uses it for

1. **Candidate words** (P3, `python -m tamka_ml.candidates`): up to 30 everyday words per course topic and language, with glosses, grounded in the language's verified words and told to leave out anything it is unsure of. Accepted rows become `pending_review` lexemes with their provenance (model, prompt SHA-256, run id, the model's confidence). Nandi candidates also need a **lead** reviewer's approval. [docs/06 §4 → Candidate words](../06-ML-AND-EVALS.md#candidate-words-p3-mltamka_mlcandidates).
2. **Exercise drafts** (M8-01 generator, M8-06 sentence mode): retrieval of verified entries → a draft → automatic checks (lexicon coverage, back-translation with NLLB, length, charset, grounding, novelty) → `pending_review` items with full provenance. [docs/06 §4](../06-ML-AND-EVALS.md#4-generation-pipeline-mvp-m8-01).
3. **An eval system** (`llm-fewshot-rag`): few-shot translation with 5 retrieved verified lexicon examples plus a glossary of the source words. [docs/06 §3](../06-ML-AND-EVALS.md#3-eval-harness-v1-m6).
4. **The word-knowledge probe** (P6): for every verified word, "What does this word mean in English?", with the gloss never shown and "I don't know" allowed, scored by fixed rules (no LLM judge). Never in the same run as drafting. [docs/06 §3 → Word-knowledge probe](../06-ML-AND-EVALS.md#word-knowledge-probe-p6-mltamka_mlevalsprobepy).

## Measured behaviour (Tamka's own data)

| Measurement | Kiswahili | Nandi / Kalenjin | Source |
| --- | --- | --- | --- |
| Word-knowledge probe, Haiku 5.5 | 23 verified words: **22 correct, 1 partly right**, 0 wrong | 5 verified words: **0 correct; 4 "I don't know", 1 wrong** | [`probe-2026-11-24T1555Z-49e0e8`](../../evals/results/probe-2026-11-24T1555Z-49e0e8.md) |
| Candidate words, Haiku 5.5, greetings | 27 proposed (all `pending_review`) | **0 proposed**: it declined to propose any Nandi word | runs `2026-11-24T1314Z-614ff1`, `2026-11-24T1316Z-e338e1` |
| Translation, Kiswahili → Kalenjin, 200-line public held-out set, Haiku 5.5 (`llm-fewshot-rag`) | n/a | **chrF++ 13.6** (95% CI 12.9–14.3), exact match 0%; the dictionary-lookup floor scores 11.3 (10.7–12.0) | [`2026-11-24T154352Z-3f3a452`](../../evals/results/2026-11-24T154352Z-3f3a452.md) |
| First generator run, Opus 5.5, 5 Kiswahili drafts for one lesson | 4 passed the automatic checks and went to review, 1 was rejected by the back-translation check (a false rejection, see the NLLB card) | n/a | [`ml/generated/2026-11-23T1102Z-93dc69.jsonl`](../../ml/generated/2026-11-23T1102Z-93dc69.jsonl) |

Read with care:

- **n is small.** Nandi has 5 verified words, below the probe's 20-word bar for showing shares, so `/quality` shows counts only. The bar will rise to 100 as more words are verified.
- **The public held-out set may be contaminated** (a published corpus; models may have seen it), and its dialect isn't recorded, so it is a Kalenjin score, not a Nandi one. The headline will be the owner-written Nandi clean set once it runs.
- The smoke set's 100 chrF++ for `llm-fewshot-rag` is **a lookup, not skill**: every reference is in the lexicon the system reads. The run's summary flags it.

## Known failure modes

- **Confident wrong answers in Nandi.** Asked what the Nandi greeting *Chamgei* means, Haiku 5.5 answered "Thank you"; the verified meaning is "hello". It said "I don't know" for the other four Nandi words, which is the behaviour we want, but one confident miss in five is why no Nandi text it writes is trusted without a lead reviewer.
- **Refusing the task in low-resource languages.** It proposed no Nandi candidate words at all. That is safer than inventing words, and it is also a measurement: the model's Nandi knowledge is not enough to draft from.
- **Grounding is lexical, not grammatical.** Sentence drafts are built only from verified words (exact NFC token matching), but agreement and grammar can still be wrong; reviewers have a reviewer-only "agreement/grammar" reject reason, and `/quality` shows what the automatic checks miss once 50 drafts are decided.
- **Hedged multi-sense answers** ("Habari": "News; greetings; how are you") can score correct on one sense; the scorer marks answers with more than 3 senses as partial.

## Gating and limits

- **Native review before any learner sees it** (CLAUDE.md rule 1): drafts and candidate words are `pending_review`; two reviewer approvals or one lead approval verify them, and Nandi AI text needs a lead. Learners only see `verified` items, each with its trust badge and provenance.
- **Never in a learner request**, never on pull requests (code and workflow guards).
- **Cost caps per run**, checked before each call against the worst case: $2 for an eval run, $0.50 for candidates, the probe and a unit build, $1 for a generator run. A model without a price row is refused. Responses are cached on disk by (model, prompt template SHA-256, request), so a re-run is free.
- **No learner data in prompts**: prompts carry course words and glosses only, never PII.
- Every run records the model, response model, prompt template SHA-256, settings, usage and cost.
