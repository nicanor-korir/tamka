"""Reason codes for rejecting and reporting content (docs/05-API.md → Trust loop).

- `REASONS`: what a reviewer may give when rejecting (`POST /reviewer/tasks/{id}/decision`).
- `REPORT_REASONS`: what a learner may pick when reporting (`POST /reports`).
- `REVIEWER_ONLY_REASONS` (M8-06): judgments only a native reviewer can make and no automatic
  check measures, such as agreement and grammar within a sentence. Learners can't pick them, and
  /quality counts them on generated drafts that passed every automatic check ("what the
  auto-checks miss").
"""

from __future__ import annotations

SHARED_REASONS = ("wrong_word", "unnatural", "wrong_dialect", "spelling", "offensive", "audio")
REVIEWER_ONLY_REASONS = ("agreement_grammar",)
REASONS = (*SHARED_REASONS, *REVIEWER_ONLY_REASONS)
REPORT_REASONS = (*SHARED_REASONS, "other")
