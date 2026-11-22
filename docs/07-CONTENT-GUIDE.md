# 07 — Content guide

Course content lives in `content/` as JSON. It's the **source of truth**; the database is loaded from it. Reviewers' decisions are written back to the DB, and `trust` is exported to JSON with `python -m tamka.content.export`, so git stays in sync.

## Layout

```
content/
  schema/course.schema.json        JSON Schema for unit files
  schema/lexicon.schema.json       JSON Schema for lexicon lines
  languages.json                   language registry
  lexicon/{lang}.jsonl             one lexeme per line
  {lang}/unit-NN-<slug>.json       one unit: guidebook + lessons + items
```

## Lexicon line (`content/lexicon/ki.jsonl`)

```json
{"id":"ki.ni_wega","lang":"ki","text":"Nĩ wega","gloss_en":"thank you","pos":"phrase","dialect":"standard","register":"neutral","trust":"pending_review","sources":["owner"],"notes":"Also 'it is good'."}
```

Required: `id`, `lang`, `text`, `gloss_en`, `trust`, `sources`. Use `dialect` for every Kalenjin entry (`nandi`, `kipsigis`, …). For Sheng (v2), set `first_seen` and `last_seen`.

## Unit file (`content/ki/unit-01-greetings.json`)

```json
{
  "id": "ki.u01", "lang": "ki", "position": 1,
  "title": "Greetings", "subtitle": "Hello, thank you, goodbye",
  "guidebook_md": "…",
  "lessons": [
    { "id": "ki.u01.l01", "position": 1, "title": "Saying hello", "est_minutes": 4,
      "items": [
        { "id": "ki.u01.l01.i01", "type": "choose_meaning", "lexemes": ["ki.wi_mwega"],
          "prompt": { "text": "Wĩ mwega?" },
          "answer": { "options": ["Are you well?", "Thank you", "Goodbye", "Good night"], "correct": 0 },
          "explanation": "Wĩ mwega? is the everyday greeting.",
          "trust": "pending_review" }
      ] }
  ]
}
```

## Writing rules

1. **Never invent language content.** If you aren't a fluent speaker of the language and dialect, every new string is `pending_review`, and you add a reviewer note in `notes`.
2. **NFC Unicode.** Type ĩ as a single code point (U+0129). The validator rejects anything else.
3. **One new idea per item.** Use short phrases. Re-use the lexemes from earlier lessons in later distractors.
4. **Distractors** must be plausible, real phrases from the same unit or earlier units. Don't use made-up words as distractors, because learners memorise them.
5. **Lesson shape:**
   - 8–12 items, ending with a `match_pairs` item;
   - at least 2 `listen_type` items when audio exists;
   - a new lexeme appears first in `choose_meaning`, then `choose_target`, then `listen_type`.
   - Exception: Nandi beta lessons have no `listen_type` until native recordings exist, and may be shorter (the seed has 7 items).
6. **Accepted answers** in `listen_type`: list common valid variants (with or without the question mark is handled by the grader; real alternatives must be listed).
7. **Explanations** are one sentence, friendly, in English, and give the meaning or the rule. No grammar jargon in units 1–3.
8. **Culture notes** go in `guidebook_md`, never in items.
9. **Register:** mark anything informal or rude. Rude content is never used in lessons.

## Loading into the database

`cd apps/api && uv run python -m tamka.content.load ../../content` (add `--dry-run` to preview, `--only-verified` in production). It's idempotent: a second run reports `0 rows changed`.

- Every string is NFC-normalised; `text_folded` (for search) is computed from `text`.
- **Revisions.** The loader hashes each entry's content (items: type, prompt, answer, explanation, lexemes; lexemes: text, glosses, pos, dialect, register, dates). Editing `notes` or `sources` is not a content change. A content change bumps `revision` and, for items, stores a snapshot in `item_revisions`.
- **Signatures.** A `verified` entry is *signed* for a revision when `reviewed_by` is non-empty and `reviewed_revision` (default 1) equals that revision. When you edit verified content, it drops to `pending_review` unless you also bump `reviewed_revision` to the new revision with the reviewer's sign-off (e.g. after the owner re-reads it). Leftover `reviewed_by` from the old text never verifies an edit.
- **Reviewer decisions win.** If the content is unchanged, the loader keeps the trust status stored in the database (reviewers decide in the app). A signed `verified` or a `rejected` in JSON is applied; an unsigned status in JSON never downgrades a reviewer's decision.
- Nothing is deleted: entries removed from JSON are listed as *stale* in the report.

## Review workflow

1. Author or generate the content, then open a PR with JSON at `trust: pending_review`.
2. CI validates it. Merging loads it into staging.
3. Reviewers approve in the app: 2 approvals verify an item (1 for owner-seeded items, where the owner is a native speaker of that language).
4. The nightly export updates `trust` in JSON with a bot commit.
5. Production loads only `verified` items.

## Seed status (this kit)

| Language | File | Items | Status |
| --- | --- | --- | --- |
| Kiswahili | `content/sw/unit-01-greetings.json`, `unit-02-market.json` | Seeds | `verified` by the owner (2026-11-22), except 7 unit-02 items still `pending_review` |
| Gĩkũyũ | `content/ki/unit-01-greetings.json` | Seeds | `verified` by the owner (2026-11-22). Unit 2 (market) is to be written with reviewers |
| Nandi | `content/kln-nandi/unit-01-greetings.json` | Seeds | Chamgei, Iamunee and Saisere come from the owner and are proposed `verified`, with the owner as reviewer (PRD open question 3). Everything else is pending |

The MVP target is 2 units × 3 lessons × 10 items for sw and ki, and 1 unit for Nandi. Grow the content with reviewers, not ahead of them.
