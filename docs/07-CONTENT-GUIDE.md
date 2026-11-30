# 07 — Content guide

Course content lives in `content/` as JSON. It's the **source of truth**; the database is loaded from it. Reviewers' decisions are written back to the DB, and `trust` is exported to JSON with `python -m tamka.content.export`, so git stays in sync.

## Layout

```
content/
  schema/course.schema.json        JSON Schema for unit files
  schema/lexicon.schema.json       JSON Schema for lexicon lines
  languages.json                   language registry
  lexicon/{lang}.jsonl             one lexeme per line
  topics/{lang}.yaml               word id → unit topic (P4; owner-editable; see Topics)
  verify/{lang}-words.yaml         words the owner verifies by hand (see Owner verification file)
  {lang}/unit-NN-<slug>.json       one unit: guidebook + lessons + items
```

## Lexicon line (`content/lexicon/ki.jsonl`)

```json
{"id":"ki.ni_wega","lang":"ki","text":"Nĩ wega","gloss_en":"thank you","pos":"phrase","dialect":"standard","register":"neutral","trust":"pending_review","sources":["owner"],"notes":"Also 'it is good'."}
```

Required: `id`, `lang`, `text`, `gloss_en`, `trust`, `sources`. Use `dialect` for every Kalenjin entry (`nandi`, `kipsigis`, …). For Sheng (v2), set `first_seen` and `last_seen`. AI candidate words (P3) also carry `sources: ["ai-candidate"]` and a `provenance` object written by `python -m tamka_ml.candidates` (docs/06 §4 → Candidate words); don't hand-edit it (it isn't part of the content hash).

- **`pos`** is one of `phrase`, `noun`, `verb`, `adjective`, `number`, `pronoun`, `interjection`, `other` (the reviewer desk offers the same list). Numerals are `number`; anything else, adverbs included, is `other`.
- **`sources`** says where the word came from: `owner`, `contributor` (suggested in the app), `seed-kit` (AI-assisted starter kit), or a **published source** with a row in docs/06 → Licence register, e.g. `hollis1909` (A. C. Hollis, *The Nandi*, 1909). A published source counts as written by a person (origin `person`), and the word page shows its credit line ("Source: A. C. Hollis, The Nandi (1909)"; `tamka.trust.provenance.PUBLISHED_SOURCES`). Add the licence row before you add a new source id.
- **`form_short`** (string) and **`variants`** (array of strings, at least one, unique) are optional and record forms a source gives: Hollis lists most Nandi nouns with a short (construct) form, and a few words with an alternative form. Copy them exactly as the source has them (NFC); never make one up. They are **content only**: the loader doesn't store them and they aren't part of the content hash, so adding or editing one never resets trust. The export writes them back untouched (like `sources`), and they stay at the source's spelling when a reviewer corrects the word in the app. The reviewer's word cards (desk and `/reviewer/words`, R-10) show them, read from `content/lexicon/<lang>.jsonl` by the API (`tamka.content.meta`).
- **`verification`** (object, optional) records the owner's decision from the owner verification file (below): `{decision: verified|rejected, by: "owner", role, via: "content/verify/<lang>-words.yaml", date, corrected_from?: {text?, gloss_en?}}`. Written only by `python -m tamka_ml.units verify`; content only (not loaded, not part of the content hash), and the export keeps it.
- **Homographs.** Two words with the same spelling but different meanings (Nandi `ui` "hard" and `ui` "go") are two lines with different ids (`kln-nandi.ui`, `kln-nandi.ui_go`). Ids must be unique; texts may repeat. Each is reviewed and verified on its own.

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

Optional item field `provenance` (object) records where an item came from; the generation CLI writes `{"source": "gen", …}` and the unit builder (P4) `{"source": "template", "template": "units-template.v1", "lexeme_ids": […], "distractor_ids": […], "run_id": "…"}` (schema `$defs.provenance`). Authored items leave it out.

## Topics (`content/topics/sw.yaml`, P4)

The unit builder (`python -m tamka_ml.units`, docs/06 §4 → Unit builder) puts every **verified** word in the unit of its topic. There are 16 topics (unit numbers per language in `ml/configs/units.v1.yaml`): greetings, introductions, numbers, market, food, family, directions, time, work, feelings, and since 2026-11-24 (owner) **body** (Body and health), **animals**, **nature** (land, sky, weather, plants), **home** (home and everyday things: door, bed, roof, rope, stool, cloth, fire, firewood…), **describing** (describing words: big, small, good, bad, colours, cold…) and **actions** (action words: run, sit, take, ask, sing…), units 11–16 in both languages. The topic of each word lives in this file:

```yaml
lang: kln-nandi
words:
  kln-nandi.kametit: family  # "mother" · pending_review · gloss keyword "mother"
  kln-nandi.ui: describing  # "hard" · pending_review · by its English gloss (owner, 2026-11-24)
```

- **The owner (or a lead) edits it.** Change a topic, or write `null` to keep a word out of every unit. Comments are only notes. Pending words can be given a topic in advance: they're used once verified. Since 2026-11-24 every Kiswahili and Nandi word has a topic, chosen from its English gloss (owner); lines changed then say "by its English gloss".
- **Suggestions.** `python -m tamka_ml.units topics --lang <lang>` (and the Units workflow, before each build) adds every word that has no line yet, with a suggested topic and why: part of speech (`number` → numbers), else English keywords in the gloss, else part of speech again (an adjective → describing, a verb → actions), else `null`. It never changes a line that's already there, so your edits stay. There is no AI in it; check the suggestions, they're a starting point.
- **AI candidate words** (P3) get their line when their batch lands: `python -m tamka_ml.candidates` (the Candidates workflow) appends `<id>: <batch topic>  # … · topic of the candidate batch` for each accepted word (since 2026-11-24, after batches without lines turned CI red). Edit it like any other line.
- **Without a line**, an AI candidate word (P3) uses the topic of its batch; any other word is unassigned and `plan` lists it. CI expects every Kiswahili and Nandi word to have a line (owner, 2026-11-24): run `python -m tamka_ml.units topics --lang <lang>` after adding words by hand.
- A word that an existing lesson already teaches stays in that lesson's unit; its line says "taught in an existing unit" and changing it has no effect.

## Owner verification file (`content/verify/kln-nandi-words.yaml`, owner 2026-11-24)

The owner (Nandi lead) can verify words by editing a file instead of clicking through `/reviewer`. `content/verify/kln-nandi-words.yaml` lists the Nandi words from Hollis (1909) (275 on 2026-11-29, all of them verified by the owner directly in the lexicon: 27 on 2026-11-25 and the rest on 2026-11-29, with 58 spellings or meanings corrected; they say `verified: yes` and the file leaves them as they are), grouped by unit topic and A–Z by meaning, each with its id, `text`, `gloss`, `pos` and `source` (Hollis, with the short form and variants the lexicon records), plus the owner's fields:

```yaml
  - id: kln-nandi.eut
    text: "eut"
    gloss: "arm, hand"
    pos: noun
    source: "Hollis 1909; short form e"
    verified: no        # yes = verify it · reject = wrong, never teach it · no = not checked yet
    fix_text:           # optional: the right spelling (then verified: yes)
    fix_gloss:          # optional: the right English meaning (then verified: yes)
```

- **Apply it**: the **Units** workflow (docs/11 → Units) runs `python -m tamka_ml.units verify --lang kln-nandi` before every build; locally `cd ml && uv run python -m tamka_ml.units verify --lang kln-nandi [--dry-run]`. For `yes`, the word's lexicon line gets `trust: verified`, `reviewed_by: ["owner"]` (the owner's signature, as on the owner's seed words; one lead approval verifies a word) and a `verification` record (who, role, via this file, date). A correction is applied first (NFC) and recorded in `corrected_from`; it is a new revision, so the signature carries `reviewed_revision` = the next one (Loading → Signatures). `reject` sets `rejected`. `no` or blank changes nothing, and never undoes an earlier decision (use `/reviewer`).
- **Safe by design.** Only words in the file are touched, and a second run changes nothing. A word whose `text` or `gloss` in the file no longer matches the lexicon (edited by hand, or corrected in the app since) is skipped with a message: write changes in `fix_text` / `fix_gloss`. A spelling or meaning correction to a word that lesson items already use is skipped too: correct it in `/reviewer`, which sends those items back for review. A bad value (`verified: maybe`), an unknown id or a `topic` key stops the run before anything is written. A word's topic stays in `content/topics/kln-nandi.yaml` (the file shows it as the group heading).
- **Database.** The deploy's content load applies the signed `verified` (or `rejected`) to staging and closes the word's review task; `lexemes.reviewed_by` is `["owner"]`. The nightly export then writes the same values back, so it never reverts a decision (and it skips entries edited on main since the deploy anyway). No extra database step is needed. Caveat: if a reviewer already corrected a pending word in the app, the file's signature is for the wrong revision and the word stays pending; approve it in `/reviewer`. A local or CI database loaded from scratch sees a corrected word at revision 1, so there it stays pending too.
- **Precedence: the file vs `/reviewer` (R-10).** One decision per word, and a decision made in the app is never overturned by the file. The file decides words that are still pending, and may change its own earlier decisions (a `yes` you later turn into `reject`, or the reverse). A word a reviewer already verified in `/reviewer` (a `user:` signature in the lexicon, written there by the nightly export) is skipped on `reject` with a message ("already verified in /reviewer… the file doesn't overturn that"); `yes` on it changes nothing and keeps the reviewers' signatures. A word a reviewer rejected in the app is skipped on `yes` ("rejected in /reviewer"). Before the nightly export has brought an app decision into the lexicon, the content load enforces the same rule on the database side: a line carrying the file's `verification` stamp never changes a word the app verified (`user:` signatures) or rejected (a reviewer's reject on the current revision); the load report lists it under "kept the decision made in /reviewer" (`kept_in_app`). To change an app decision, use `/reviewer` (correct the word) or withdraw an approval with `python -m tamka.trust.revoke`. A word corrected in the app is skipped by the file because its text or gloss no longer matches (see Safe by design), and the loader keeps the correction (Loading → `behind`). So the owner can use both: the file for long runs of Hollis words, `/reviewer/words?lang=kln-nandi&source=hollis1909` for the same words with their short forms on the card.
- **Learn and Review.** Verified words get template lessons in their topic's unit on the next Units run; items are served once they and all their words are verified, and learning them makes the FSRS cards for Review. Unverified and rejected words never reach learners.
- **Studio.** `verify` also writes `research/voices/studio/scripts/kln-nandi/20-verify-words.tsv`: every word of the file that isn't rejected, with its current text and `verified` or `pending` in the source column (research/voices/studio/README.md).
- **Keep it in step with the lexicon.** An id the file lists must exist in the lexicon (`verify` stops otherwise), and its `text` / `gloss` must match the lexicon line, or the word is skipped. When words are renamed, removed or edited in the lexicon by hand, update the file the same day (and the topics file: every word has exactly one line there).

## Verifying words in bulk (owner, 2026-11-25)

Use one of the two paths that leave a review trail; next time, don't edit the lexicon by hand.

(This section is about **words**. For **lesson items** in bulk, a lead signs off one lesson at a time in `/reviewer/lessons`, R-14: see Review workflow → Signing off a lesson.)

1. **`/reviewer/words`** (R-10), e.g. `/reviewer/words?lang=kln-nandi&source=hollis1909`: one word at a time, keyboard only (**A** approve, **E** correct, **R** then 1–4 reject, **S** skip, **J** / **K** move). A lead's approval verifies the word at once. Every keypress is a reviewer decision, so the word's history, the reviewer figures and `/admin` show it, and the nightly export writes the signature back to content/.
2. **The owner verification file** (above): set `verified: yes` (or `reject`, or `fix_text` / `fix_gloss`) in `content/verify/kln-nandi-words.yaml`, push, then run **GitHub → Actions → Units** (lang `kln-nandi`). The lexicon line gets the owner's signature **and** a `verification` record (who, role, via the file, date), so the decision is traceable in git.

**Direct lexicon edits bypass the trail.** Writing `trust: verified` and `reviewed_by: ["owner"]` straight into `content/lexicon/<lang>.jsonl` works (the loader accepts the signature) but records no decision and no `verification`: the desk's history, the reviewer figures and `/admin` see nothing, and the verify file and the topics file fall out of step. The owner did this for 28 Nandi words on 2026-11-25 (commits `513d546`, `0d62d50`). Their trail is backfilled by

```
python -m tamka.admin backfill-content-approvals --email <owner email> --lang kln-nandi \
  --at 2026-11-25T06:09:39Z --commit 513d546 [--dry-run]
```

which makes the account the language's lead (a `role_events` row) if it isn't one, and records one `approve` decision by it for every verified word signed `owner` with no approval at its revision, dated `--at` and marked in the decision's `correction` as `{"note": "backfilled from content signature (owner edit)", "content_commit": "513d546"}` (`tamka/trust/backfill.py`). It never changes a word (trust, signature, revision, text), and a second run changes nothing. The release step of both stacks runs it on every deploy when `OWNER_EMAIL` is set in the server's `.env`; the staging deploy writes `OWNER_EMAIL` from the repository variable of the same name (Settings → Secrets and variables → Actions → Variables), so no SSH is needed. Words signed `owner` later by hand would get the same date: use paths 1 or 2 instead.

**2026-11-29: the owner signed every remaining Nandi word by hand** (commit `911632d`, 281 words, 58 with a corrected spelling or meaning). The release step's backfill now runs with `--at 2026-11-29T16:42:36Z --commit 911632d`, so those approvals carry that date (the 28 words of 2026-11-25 already have theirs on staging; a database without them would date them 2026-11-29 too). A corrected word is a new revision in a database that already holds the old text (staging, production), and `reviewed_by` alone signs revision 1, so the 58 corrected lines also carry `"reviewed_revision": 2` (what `units verify` writes for a `fix_text` / `fix_gloss`); the backfill then records the approval at revision 2. Same caveat as the verify file: a database loaded from scratch sees those 58 at revision 1, so there they stay pending (approve them in `/reviewer` if that matters, e.g. on a rebuilt database).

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
8. **Culture notes** go in `guidebook_md`, never in items. In `guidebook_md`, `*italic*` is only for target-language words and phrases, and a table column headed with the language's name ("Kiswahili") holds target-language text: the guidebook page marks both with the language's `lang`, so screen readers switch voice (M7-01). Quote English letters and words instead ('e' in 'bed').
9. **Register:** mark anything informal or rude. Rude content is never used in lessons.

## Loading into the database

`cd apps/api && uv run python -m tamka.content.load ../../content` (add `--dry-run` to preview, `--only-verified` in production). It's idempotent: a second run reports `0 rows changed`.

- Every string is NFC-normalised; `text_folded` (for search) is computed from `text`.
- **Revisions.** The loader hashes each entry's content (items: type, prompt, answer, explanation, lexemes; lexemes: text, glosses, pos, dialect, register, dates). Editing `notes` or `sources` is not a content change. A content change bumps `revision` and, for items, stores a snapshot in `item_revisions`.
- **Signatures.** A `verified` entry is *signed* for a revision when `reviewed_by` is non-empty and `reviewed_revision` (default 1) equals that revision. When you edit verified content, it drops to `pending_review` unless you also bump `reviewed_revision` to the new revision with the reviewer's sign-off (e.g. after the owner re-reads it). Leftover `reviewed_by` from the old text never verifies an edit. `reviewed_revision` can also be a list, e.g. `[1, 2]`: the same signed text is revision 2 in a database that held the old text (staging) and revision 1 in one loaded from scratch (CI, a new production), and the list signs both. Use it when the owner dictates a change to verified text (first used 2026-11-30 for the Nandi "Bye bye" → "Goodbye" edit in `kln-nandi/unit-01-greetings.json`); the export keeps the list while it contains the database's revision.
- **Reviewer decisions win.** If the content is unchanged, the loader keeps the trust status stored in the database (reviewers decide in the app). A signed `verified` or a `rejected` in JSON is applied; an unsigned status in JSON never downgrades a reviewer's decision.
- Nothing is deleted: entries removed from JSON are listed as *stale* in the report.

## Audio (M1-03)

**What gets audio.** An item needs audio when `prompt.audio` is true or its type is `listen_type`. It speaks the prompt `text` (e.g. `choose_meaning`) or, for `listen_type`, the first `accepted` answer. Every lexeme also gets one clip (for the lexicon page). `items.audio_status` is `not_needed`, `missing` or `ready`; the pipeline maintains it after the loader runs.

**Native first.** A native recording always wins: a target with one is never synthesised, and uploading one removes that target's synthetic rows. Synthetic audio is always labelled "Synthetic voice" in the UI (`AudioSourceLabel` in `packages/ui`), and since P2 learners hear a synthetic clip **only after a reviewer of the language approved it** in a listen check (below).

- **Kiswahili: native recordings only** (owner, 2026-11-24). Sauti TTS failed the listening test (docs/12) and MMS-TTS (`facebook/mms-tts-swh`, `facebook/mms-tts-kik`, CC BY-NC 4.0) is non-commercial, so MMS clips are stored `retired` and never served. Kiswahili items without a native recording are `missing` ("Audio coming soon"; listening items are skipped) until a reviewer records them.
- **Nandi: native first, then reviewer-approved Kakara drafts** (owner, 2026-11-24). For verified Nandi words and items without a native recording, `tamka_ml.tts.kakara` makes a draft with Kakara's male voice; it is never served until a Nandi reviewer says it sounds right.

**A word's clip covers its items.** An item whose audio says exactly one of its words (same text after NFC, trimming and ignoring case: e.g. the choose_meaning prompt "Chamgei" practising the word "Chamgei") plays that word's clip, so recording the word is enough. The word page plays an item's clip when the word has none.

**Files.** Ogg Opus, 24 kbps, mono, 24 kHz: the offline pipeline (≤ 40 KB, about 13 s; a bigger clip fails the run before anything is uploaded) and, since P2, reviewer recordings too (transcoded on upload, ≤ 15 s). Stored privately at `audio/{lang}/{item_or_lexeme_id}/{native|synthetic}-{sha256[:12]}.opus` and served through 1-hour signed URLs. Synthetic rows have `speaker = mms-tts-{swh|kik}@{model revision}` (retired) or `Kakara (KalenjinAI), synthetic`; native rows have the speaker's credit.

**Text rules for TTS.** Write numerals as words (the batch refuses digits), and use only letters the model knows (Gĩkũyũ ĩ and ũ are fine). Anything else is reported as an error instead of being silently dropped.

**Synthetic audio** (from `ml/`, after loading content; needs `docker compose up -d db storage`):

```sh
uv run python -m tamka_ml.tts.batch plan        # DB + bucket → .cache/tts/jobs.jsonl
# synthesis needs PyTorch: on Linux run `uv run --extra tts python -m tamka_ml.tts.synth ...`;
# on macOS x86_64 (no PyTorch wheels) run it in a container:
docker run --rm -v "$PWD/..:/repo" -w /repo/ml -e UV_PROJECT_ENVIRONMENT=/opt/venv \
  -e UV_CACHE_DIR=/repo/ml/.cache/uv -e UV_LINK_MODE=copy -e HF_HOME=/repo/ml/.cache/hf \
  python:3.12-slim sh -c "pip install -q uv && uv sync --locked --no-dev --extra tts && \
  uv run --no-sync python -m tamka_ml.tts.synth --jobs .cache/tts/jobs.jsonl --out .cache/tts/wav"
uv run python -m tamka_ml.tts.batch apply       # encode (ffmpeg) → upload → audio_assets → audio_status
uv run python -m tamka_ml.tts.batch status      # recompute audio_status and print counts
```

On Linux, `uv run --extra tts python -m tamka_ml.tts.batch run` does all three steps (that's what `.github/workflows/tts.yml` runs). Re-runs only redo targets whose text or model revision changed. `ml/.cache/` (jobs, WAVs, model cache) is gitignored; never commit audio. Since P2 the batch's clips are registered `retired` (never served): the MMS code is kept only until a replacement wins.

**Kakara drafts (Nandi, P2).** `python -m tamka_ml.tts.kakara --dry-run` lists the verified Nandi words and items that have no native recording and no draft yet; without `--dry-run` it voices them (Kakara male voice, CPU) and registers each as a `pending` draft. On staging it runs from the `TTS Kakara` workflow (docs/11 → Kakara drafts on staging). Drafts appear in the reviewer desk for a listen check.

**Native recordings.** Name each file after its item or lexeme id (`kln-nandi.chamgei.wav`, `ki.u01.l01.i05.m4a`; any format ffmpeg reads), put them in one folder per speaker, and run `uv run python -m tamka_ml.tts.native <folder> --speaker "<credit>"`. A lexeme recording also covers each linked item whose audio says exactly that lexeme's text. Only upload recordings from people who agreed to it (`docs/09-DATA-ETHICS-PRIVACY.md`); learner audio never goes through this tool.

**Reviewer recordings (M7-08; words and Opus, P2).** Reviewers can also record in the desk: "Record it in your voice" on an item task card shows the exact text (the same audio text the TTS batch speaks); on a **word** task card it shows the word, and says which lesson items its clip also plays in. The upload is a `native` clip, transcoded to Opus, credited only if the reviewer chose credit. Unlike the offline uploader it keeps the target's synthetic rows, so deleting the recording falls back to an approved synthetic clip, if any; native still wins while it exists.

**Needs audio** (`/reviewer/audio`, the "Needs audio" button in `/reviewer`). Every verified word and lesson item in your languages that learners can't hear in a native voice, Nandi first, then in course order (words first), with the counts at the top ("Nandi: 12 of 100 words have native audio; …"). Items that say exactly one of their words aren't listed: recording the word covers them. Pick one and record it the same way (same consent; play, re-record, delete). Tags say what learners hear meanwhile ("Synthetic voice for now") and whether a synthetic draft waits for you ("Listen check").

**Listen check** (Nandi, P2). A Kakara draft shows a "Listen check: synthetic voice" box (in Needs audio and on the word or item task card): play it and answer **Sounds right** (learners hear it, labelled "Synthetic voice", until someone records it natively) or **Doesn't sound right** (it's taken out; the word stays in Needs audio), with an optional note ("wrong stress", "too fast"). One "Sounds right" from any Nandi reviewer (or lead) is enough; an approved clip can still be taken out later with "Doesn't sound right". Judge it as a Nandi speaker: would a learner copying it say the word right? Every check is kept as a rating of the voice. A reviewer's recording is pinned to the item revision it was recorded for (owner decision 2026-11-23): once a correction makes a new revision, the clip is hidden from learners (they get the synthetic clip, if any) and the task card shows "Recorded for an earlier version — confirm or re-record". The reviewer who recorded it (or a lead for the language) confirms it if it still matches the text, or records again. The TTS batch ignores such clips, so the item gets synthetic audio meanwhile.

## Review workflow

1. Author or generate the content, then open a PR with JSON at `trust: pending_review`.
   - **Generated drafts** (M8-01, `python -m tamka_ml.generate`; docs/06 §4) arrive the same way: the lead runs the Generate workflow, reviews the artifact (the run record lists every draft with its checks, including the rejected ones) and commits the unit file and `ml/generated/<run_id>.jsonl`. Only drafts that passed every automatic check are in the unit file. They are appended to the end of the lesson with ids `<lesson>.g<run>.NN`, `trust: pending_review`, a reviewer TODO in `notes` and an item `provenance` (`source: "gen"`, model, prompt hash, retrieved ids, scores, checks, seed, run id). Their origin is `ai_generated`, so the app says "Drafted by AI"; reviewers see the automatic checks on the task card and approve, correct or reject like any item. Don't hand-edit `provenance`; it isn't part of the content hash, so changing it never resets trust. A rejected draft stays in JSON as `rejected` (step 4), never served. **Sentence drafts** (M8-06, `--mode sentence`, provenance `mode: "sentence"`) are 2 to 5 words built only from whole verified entries; the checks can't judge whether the words agree (noun class, subject and object markers) or whether the grammar holds, so that is the reviewer's job: reject with **Agreement / grammar** (`agreement_grammar`, a reason only reviewers can give; learners can't report it). /quality counts these reasons on drafts that passed every automatic check ("What the auto-checks miss").
2. CI validates it. Merging loads it into staging.
3. Reviewers approve in the app: 2 approvals verify an item (1 for owner-seeded items, where the owner is a native speaker of that language).
   - **Words** (M7-07) are reviewed the same way in `/reviewer`: every `pending_review` lexeme gets a `lexeme` task (filter the queue by "Words"); reviewers approve, correct (word, meaning, part of speech, dialect, politeness, notes: a new revision, back to pending) or reject. Two approvals verify a word, one for owner-sourced words, and a lead counts as two. **Lesson items are only served once every word they use is verified**, so check a unit's words along with its items. **Correcting a word's spelling sends its verified items back to review** (owner decision 2026-11-23): each gets a new `revision` task, and its history says "word spelling changed: <old> → <new>". Check that the item's text matches the new spelling, and correct the item if it doesn't. A meaning-only correction leaves the items alone.
   - **AI candidate words** (P3). To reach 300 Kiswahili and 100 Nandi words, a low-cost AI model proposes up to 30 everyday words per unit topic (the owner runs the **Candidates** workflow; docs/11 → Candidate words). They arrive in the queue as ordinary word tasks, marked "Drafted by AI" with a "Proposed by an AI model, which can invent words" line, the model, the topic, the model's own confidence and the batch id under **Where it came from**. **Treat every one as unchecked: AI models invent plausible-looking words in Kiswahili and, much more often, in Nandi.** For each word, ask:
     1. *Is it a real word that people use?* If you have never heard it and can't confirm it, reject it with **Made-up word**. Don't approve a word because it looks right; skip it if you're unsure.
     2. *Does it mean the English gloss?* A real word with the wrong or too narrow/broad meaning: correct the meaning if you're sure, otherwise reject with **Wrong meaning**.
     3. *Is it from this language and dialect?* A Kiswahili, Sheng or English word offered as Nandi (or an English word as Kiswahili) is **Another language**. A Kalenjin word that isn't said this way in Nandi (e.g. a Kipsigis form) is **Wrong dialect**.
     4. *Is it spelled the usual way?* Fix a small spelling slip with a correction; reject with **Spelling** if the right spelling isn't clear.
     5. Part of speech and politeness are the model's guess: correct them if they're wrong (that doesn't make the word bad).
     These five reasons (plus Unnatural and Offensive) are on every word card. They feed the **AI-proposed words** panel on /quality: the share of candidates reviewers reject or have to correct per language (a word you correct before approving counts against the AI too, owner decision 2026-11-24), with a 95% interval, once 50 are decided. A rejected candidate stays in the database and in JSON as `rejected`, and the next batch is told not to propose it again. **Nandi candidates need a lead's approval** (owner, P3): approvals from other Nandi reviewers are recorded, but the word is verified only once a Nandi lead approves it; a lead's approval alone is enough. The model's confidence is shown for context only: a 95% is no evidence that the word exists.
   - **Reviewing words fast (`/reviewer/words`, R-10).** For hundreds of words (the AI candidates, the Hollis 1909 Nandi words), the desk's **Review words (N)** link opens a one-word-at-a-time review for one language: filter by **topic** (the topics file, else the candidate batch's topic; "No topic") and **source** (AI candidate, Hollis 1909, suggested by a reviewer, owner, starter kit), in the order *topic, then A to Z* or *oldest first*, with "12 of 30 in Food" as you go. The card shows the word, its meaning, part of speech, politeness, topic, source, an AI candidate's confidence and batch, a Hollis word's short form and variants, and its clip if there is one, and says what your approval does ("counts as two and verifies the word" for a lead; "the first of two; another reviewer confirms it", or "…; a lead must confirm" on a word that needs a lead). Keys: **A** approve, **E** correct (word, meaning, part of speech; Enter saves, Escape cancels), **R** reject then **1** not a real word, **2** wrong meaning, **3** wrong spelling, **4** other, **S** skip, **J** / **K** next and previous. Each word is its own decision through the usual endpoint and rules (two approvals verify, a lead counts as two, a suggester can't decide their own word unless a lead): there is no "approve all", and holding a key down decides nothing more. The result is announced and focus moves to the next word; the list beside the card shows what you decided. For other corrections (dialect, politeness, notes) or the word's history, open it on the desk.
   - **Signing off a lesson (`/reviewer/lessons`, R-14, leads only; owner decision 2026-11-30).** For template lessons (the Units workflow builds hundreds of items at a time), a lead for the language can sign off a whole lesson instead of approving each item on the desk. The desk's **Sign off lessons** link (shown to leads only) opens the list: units, then lessons, each with its pending, verified and rejected counts and a **Review lesson** link; **Waiting** shows only lessons with items pending, and the header says "12 of 70 lessons signed". The lesson page shows every item on one screen as learners will see it (the prompt, the correct answer marked, every option or pair, the accepted answers, the clip, the badge) and the words it uses with their trust. Each item is **kept** unless you **drop** it (pick at least one reason, optionally a note for other reviewers) or **fix** it ("Fix it on the desk" opens its task there; reload the lesson afterwards, since a correction is a new revision). Then **Approve lesson (N items)** shows what will happen ("6 items approved with your signature, 1 item rejected") and asks you to confirm. This is still not an "approve all": it is one lesson at a time, after seeing every item, by a lead, and **each item is recorded as its own decision by you**, through the same rules as the desk (your signature, the item's revision, the lead weight, reports resolved). Words aren't approved here: an item whose word isn't verified yet stays out of lessons and the result says "blocked by word …" with a link to review that word. If the lesson changed since you opened it, nothing is saved and the page asks you to reload it.
   - **Suggest a word.** Reviewers can add a missing word from the desk ("Suggest a word" → `/reviewer/suggest`): language (one of theirs), word, meaning, an optional example sentence, where people say it (their dialect), politeness, and optionally the part of speech. It becomes a `pending_review` lexeme with `sources: ["contributor"]` and a `new_lexeme` task that someone else must approve (the suggester can't), unless the suggester is a lead for that language: a lead may approve their own word, and that verifies it (owner decision 2026-11-23). Learners can't suggest words in the MVP. The artboard's optional recording isn't on the suggest form: record the word on its task card or in Needs audio instead (P2).
4. The export writes reviewers' decisions back to JSON: `cd apps/api && uv run python -m tamka.content.export ../../content` (`--dry-run` to preview). It updates `trust`, `reviewed_by` (`user:<id>` for in-app reviewers) and `reviewed_revision`, and for items a reviewer corrected, `prompt`, `answer` and `explanation`; for words a reviewer corrected, `text`, `gloss_en`, `pos`, `dialect`, `register` and `notes`. Words suggested in the app are appended to `content/lexicon/<lang>.jsonl` (pending or verified; rejected suggestions stay out). The loader keeps an app correction when the JSON still has the older text (reported as "export needed"). Loading the exported JSON afterwards changes nothing. The nightly **Export reviews** workflow runs it on staging and merges the result into `content/` on main as a `github-actions[bot]` commit, skipping any entry edited on main since the deploy (docs/11 → Nightly export of review decisions). Run it by hand before editing content that reviewers are working on.
   - **Template items** (P4, `python -m tamka_ml.units`, the **Units** workflow; docs/11 → Units). New lessons built only from verified words, with no AI-written text: "what does this word mean?", "which word means …?", "type what you hear" (only for words with a recording) and a matching exercise. They're `pending_review` with a TODO in `notes` and a `provenance` of `source: "template"`; the task card's **Where it came from** lists source `template` and the template version. The words are already checked, so check the exercise: is the word's meaning the right answer here, and could any wrong option or pair also be right (two words for "boy", one spelling with two meanings)? The builder avoids those it can detect (same spelling, same or overlapping gloss). Each item needs the usual approvals.
   - **Owner decision (open): may template items skip review?** They contain only verified words and their verified glosses, so the remaining risk is a confusing option, not wrong language. The builder has `--auto-verify-templates`, which writes them `verified` (`reviewed_by: ["auto:units-template.v1"]`) so they reach learners as soon as their words are verified. It is **off**, isn't offered by the Units workflow, and stays off until the owner approves it; until then every template item goes through review.
   - **Sentence drafts** from the Units workflow are ordinary generated drafts (step 1, "Sentence drafts").
5. Production loads only `verified` items (`--only-verified`, docs/13). It opens no review tasks (reviewers work on staging). An item it already serves that git now marks `rejected` stops being served on the next deploy; an edit that isn't signed yet leaves the last verified text in place until it is.
6. **Labelling rejected drafts (leads, optional, M8-01).** Drafts the automatic checks rejected never reach the queue, so nobody knows whether a check threw away a good one. A lead for the language can read them in `ml/generated/<run_id>.jsonl` (lines with `"status": "rejected"`: target text, English, back-translation, reasons) and record a verdict in `ml/generated/labels/<anything>.jsonl`, one line per draft: `{"run_id": "…", "index": 3, "good": true}` (`good`: a native speaker would approve it as drafted; one that would need an edit is `false`). Optionally add `"label": "false_rejection"` (or `"true_rejection"`), `"source"` (who you are, e.g. `"owner"`), `"date"` and a short `"note"`. Label only drafts you're sure about, and don't fix or retype the text. Labels feed the calibration report (docs/06 §4 → Calibration): without them, "wrongly rejected" is not measured and every rejected draft counts as bad. Labels on accepted drafts are ignored (reviewers decide those in the app).

## Seed status (this kit)

| Language | File | Items | Status |
| --- | --- | --- | --- |
| Kiswahili | `content/sw/unit-01-greetings.json`, `unit-02-market.json` | Seeds | `verified` by the owner (2026-11-22), except 7 unit-02 items still `pending_review` |
| Gĩkũyũ | `content/ki/unit-01-greetings.json` | Seeds | `verified` by the owner (2026-11-22). Unit 2 (market) is to be written with reviewers |
| Nandi | `content/kln-nandi/unit-01-greetings.json` | Seeds | Chamgei, Iamunee and Saisere come from the owner and are proposed `verified`, with the owner as reviewer (PRD open question 3). Everything else is pending |
| Units 3–16 (sw), 2–16 (Nandi) | `content/<lang>/unit-NN-<topic>.json` | Made by the Units workflow (P4) | Template items and sentence drafts, all `pending_review`, from verified words only; not on /learn until verified. Topics in `content/topics/<lang>.yaml` (suggestions pre-filled 2026-11-24 for the owner to review) |
| Nandi words | `content/lexicon/kln-nandi.jsonl` | 281 words: 275 from Hollis 1909 (owner, 2026-11-24) and 6 from the owner | All `verified`, signed by the owner (Nandi lead): the Hollis words directly in the lexicon (27 on 2026-11-25, the rest on 2026-11-29, when the owner corrected 58 spellings or meanings, added keswek, kii, saramek and segetiet, and removed itokut, kaoindet, kiito, mukanget and sutek). No lesson uses the Hollis words yet; the Units workflow builds template lessons from them. A corrected word is a new revision in the database: see "Verifying words in bulk" for its signature |

The MVP target is 2 units × 3 lessons × 10 items for sw and ki, and 1 unit for Nandi. Grow the content with reviewers, not ahead of them.
