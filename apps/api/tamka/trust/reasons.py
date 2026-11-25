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
- `WORD_REVIEW_REASONS` (R-10): the four the fast word review offers (owner brief 2026-11-25):
  not a real word, wrong meaning, wrong spelling, other. `other` is the learners' "Something
  else" code, accepted from reviewers too since R-10 (a reject names what's wrong whenever one of
  the others fits).
"""

from __future__ import annotations

SHARED_REASONS = ("wrong_word", "unnatural", "wrong_dialect", "spelling", "offensive", "audio")
REVIEWER_ONLY_REASONS = ("agreement_grammar",)
WORD_REASONS = ("made_up_word", "wrong_meaning", "other_language_leak")
OTHER = "other"
REASONS = (*SHARED_REASONS, *REVIEWER_ONLY_REASONS, *WORD_REASONS, OTHER)
REPORT_REASONS = (*SHARED_REASONS, OTHER)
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
# The fast word review's reject picker (R-10), in order: keys 1 to 4.
WORD_REVIEW_REASONS = ("made_up_word", "wrong_meaning", "spelling", OTHER)
