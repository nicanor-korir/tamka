"""Candidate-word queue (P3; docs/06-ML-AND-EVALS.md §4 → Candidate words).

    uv run python -m tamka_ml.candidates --lang sw --topic greetings --max 30 [--dry-run]

A cheap model (`CANDIDATES_MODEL`, default Claude Haiku 5.5) proposes new everyday words for one
topic of the unit outline, grounded in the language's verified words (as style examples) and told
every existing word of the language (so it proposes new ones). Its JSON reply is parsed strictly
and every candidate is NFC-normalised and filtered, each rejection with a stable tag
(`CandidateTag`): malformed, empty, too long, bad characters, same as its gloss, duplicate,
over the batch limit. Accepted candidates are appended to `content/lexicon/<lang>.jsonl` as
`pending_review` lexemes with `sources: ["ai-candidate"]` and a `provenance` (model, prompt
template SHA-256, topic, run id, the model's confidence, date; Nandi: `needs_lead`), so they reach
the reviewer desk as word tasks. Every candidate, accepted or not, is in the run record
`ml/generated/candidates/<run_id>.jsonl` with the cost and tokens. Learners never see a candidate
until native reviewers verify it (CLAUDE.md rule 1).
"""
