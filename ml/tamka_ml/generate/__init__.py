"""Grounded generation (M8-01; docs/06-ML-AND-EVALS.md §4).

    uv run python -m tamka_ml.generate --config configs/generate.v1.yaml --lang sw \
        --lesson sw.u02.l01 --type choose_meaning --lexemes sw.nataka,sw.nyanya --n 5 [--dry-run]

lesson spec → retrieve (verified lexicon + verified example items; lexical match only) → draft
(LLM, JSON) → checks (lexicon coverage, back-translation chrF++, self-rated confidence, NFC +
characters, distractors) → accepted drafts appended to the lesson as `pending_review` items with
an item `provenance` ({source: "gen", …}), every draft (accepted and rejected, with reasons and
scores) in `ml/generated/<run_id>.jsonl`. Learners never see a draft until reviewers verify it
(CLAUDE.md rule 1); the item's origin is `ai_generated` (rule 2).
"""
