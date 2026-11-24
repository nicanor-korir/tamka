"""Reason codes for rejecting and reporting content (docs/05-API.md → Trust loop).

- `REASONS`: what a reviewer may give when rejecting (`POST /reviewer/tasks/{id}/decision`).
- `REPORT_REASONS`: what a learner may pick when reporting (`POST /reports`).
- `REVIEWER_ONLY_REASONS` (M8-06): judgments only a native reviewer can make and no automatic
  check measures, such as agreement and grammar within a sentence. Learners can't pick them, and
  /quality counts them on generated drafts that passed every automatic check ("what the
  auto-checks miss").
- `WORD_REASONS` (P3): reject reasons for a word (lexeme task), above all for AI candidate words:
  a made-up word, a wrong meaning, a word from another language. With the shared `wrong_dialect`
  and `spelling` they are the five reasons the owner asked for, and /quality breaks the candidate
  rejection rate down by them. Reviewer-only too: learners can't report with them.
"""

from __future__ import annotations

SHARED_REASONS = ("wrong_word", "unnatural", "wrong_dialect", "spelling", "offensive", "audio")
REVIEWER_ONLY_REASONS = ("agreement_grammar",)
WORD_REASONS = ("made_up_word", "wrong_meaning", "other_language_leak")
REASONS = (*SHARED_REASONS, *REVIEWER_ONLY_REASONS, *WORD_REASONS)
REPORT_REASONS = (*SHARED_REASONS, "other")
# What the word card offers, in order (P3): the owner's five first, then the general ones.
WORD_CARD_REASONS = (
    "made_up_word",
    "wrong_meaning",
    "wrong_dialect",
    "other_language_leak",
    "spelling",
    "unnatural",
    "offensive",
)
