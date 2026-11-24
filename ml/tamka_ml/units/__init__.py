"""Unit builder (P4; docs/06-ML-AND-EVALS.md §4 → Unit builder).

    uv run python -m tamka_ml.units plan|topics|verify|build --lang sw|kln-nandi [--units 1-16] …

Fills the 16-unit outline (greetings … actions, `configs/units.v1.yaml`) from **verified** words:

- **topics**: each word's unit topic comes from the owner-editable `content/topics/<lang>.yaml`,
  else from a P3 candidate's `provenance.topic`; `topics` pre-fills the file with a deterministic
  English-gloss heuristic (no LLM) for the owner to review.
- **template items** (no AI text): choose_meaning, choose_target, listen_type (only for words with
  a servable clip) and match_pairs, built only from verified lexemes, `pending_review`, with
  provenance `{source: "template", …}`. Making them costs nothing.
- **verify** (`verify.py`): the owner verification file `content/verify/<lang>-words.yaml`
  (verified / rejected / corrected words, signed by the owner) and the studio script it feeds.
- **sentence drafts** (LLM): the M8-06 generator in sentence mode, one call per lesson of a unit
  with enough verified words, under one cost cap for the whole build.

Nothing here writes Kenyan-language text: every target-language string is copied from a verified
lexicon entry (or comes from the generator, whose checks only accept whole verified entries).
"""
