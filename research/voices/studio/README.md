# Voice recording studio

A small local page for recording your own voice, line by line, as training data for a future
Tamka TTS voice: **Kiswahili first, then Nandi**. Everything stays on your Mac, except word takes
you choose to export and upload as native clips (section 10, R-11). The studio
uploads nothing, downloads no model and needs no GPU. Training comes later, as a separate task
with its own approval ([docs/12 → Recording studio](../../../docs/12-OWN-VOICES.md#recording-studio)).

💻 = something you do on your Mac, in your own terminal or browser. (The studio can't run inside
the Claude sandbox, because it needs to open a local port and the microphone.)

## 1. Start it

💻 Plug in the USB microphone first, so the browser can see it.

💻 In a terminal, from the repo root:

```sh
cd research/voices
uv run python -m tamka_voices.studio
```

It prints `Tamka voice studio: http://127.0.0.1:8765`. If 8765 is busy it takes the next free
port and prints that one. Stop it with Ctrl+C.

💻 Open that address in Chrome, Firefox or Safari. Use `127.0.0.1` or `localhost`: browsers only
allow the microphone on a secure page, and those two count as secure. The server only listens on
127.0.0.1, so no other computer on your network can reach it.

## 2. The first time: speaker and consent

💻 Under **Speaker**, choose **New speaker…** and type a short name (`a-z`, `0-9`, `-`, `_`, e.g.
`nicanor`). Pick the **Language** (Kiswahili, then later Nandi).

💻 The consent form appears. Nothing is pre-ticked:

| Box | Required? |
| --- | --- |
| I am 18 or over | Yes |
| Tamka may use these recordings to train text-to-speech voices | Yes |
| A voice trained on them may be used in the Tamka product | No |
| Credit me by name (then type the name) | No |
| The recordings themselves may be shared outside Tamka (e.g. an open dataset) | No (default: not shared) |

Recording stays blocked until both required boxes are ticked. Your answers, the date and the exact
text you agreed to are saved to `recordings/<speaker>/consent.json`. This follows the
voice-donation rules in [docs/09](../../../docs/09-DATA-ETHICS-PRIVACY.md) (consent first, nothing
pre-ticked, withdrawal deletes everything), adapted for recordings that never leave your Mac.

## 3. Pick the microphone and check the level

💻 Press **Turn on the microphone** and allow access. Then choose the USB mic under **Input
device** (the browser remembers it).

The studio asks the browser to turn off echo cancellation, noise suppression and automatic gain,
so you get the raw signal at the mic's own sample rate (normally 48 kHz). The line under the meter
shows the device, the rate and the method; a yellow note appears if the browser kept any
processing on.

💻 Read a line out loud and watch the **Input level** meter. Aim for your loudest syllables to
reach the mark at -12 dBFS, around -12 to -6. The bar turns amber above -6 and red when the
signal clips; if it does, turn the mic's gain down.

## 4. Record

One line at a time: its id, the text in large type, the English gloss if there is one, and where
it came from.

| Key | Does |
| --- | --- |
| <kbd>Space</kbd> | Record / stop |
| <kbd>P</kbd> or <kbd>Enter</kbd> | Play the take |
| <kbd>R</kbd> | Re-take (record the line again) |
| <kbd>→</kbd> | Accept the take and go to the next line |
| <kbd>←</kbd> | Previous line |
| <kbd>S</kbd> | Skip the line, with a reason |
| <kbd>E</kbd> | Corpus lines only: edit the text, then record it (section 11) |

Every key has a button too. Shortcuts pause while you type in a field. On a focused button, Space
and Enter press that button.

The rhythm: <kbd>Space</kbd>, wait half a second, read the line, wait half a second,
<kbd>Space</kbd>. Listen with <kbd>P</kbd>. Happy? Press <kbd>→</kbd>. If not, press <kbd>R</kbd>.

**Take check.** When you stop, the page measures the take right away. The server measures the
saved file again, and only the server's numbers are logged. It warns about:

- clipping (samples at full scale);
- too quiet (peak under -20 dBFS, or speech under -40 dBFS);
- silence at the start or end: none (under 0.1 s, so speech may be cut off) or too much (over 1 s);
- a noisy room (noise floor above -50 dBFS, or less than 25 dB between speech and noise);
- a duration that doesn't fit the text (more than 20 letters a second, or under 4).

These are warnings only. You decide whether to accept the take, and the warnings are saved with it.

**Progress** shows lines done (accepted or skipped) out of the total, accepted minutes, skipped
lines and the time since your first take this session. After 45 minutes it suggests a break.

**Placeholder lines.** The verified script includes `Jina langu ni …` ("My name is …"), which is a
frame rather than a whole sentence. The page flags it. You decide: record it as written, skip it,
or write a full sentence of your own (see 6).

**Lines that can't be recorded.** Once the Nandi clean eval set exists
(`evals/sets/*kln-nandi*/clean*`, plan step P6), any script line that matches one of its texts
(`src` or `refs`, in any language; ignoring case and punctuation) is greyed out and the server
refuses takes for it. Eval sentences must never end up in training data.

## 5. Room and mic tips

- A quiet room with soft surfaces (curtains, a sofa, a bed). Switch off fans, the AC and
  notifications. Record when the street is quiet.
- Keep the same distance, about **15–20 cm** from the mic, a little off to the side, with a
  **pop filter** if you have one. Use the same mic, room and position every session.
- Use the same gain every session, set so peaks land around -12 to -6 dBFS.
- Keep sessions **under an hour**, with breaks. Drink water. Stop if your voice gets tired or
  hoarse: a tired voice doesn't match the rest of the set.
- Keep a consistent, natural tone and pace, the way you'd say the line to a learner. Don't act.
- Re-take anything with a stumble, a click, a cough or a background noise. Clean takes matter more
  than many takes.

## 6. Your own sentences

The script comes from **verified lesson text**: `scripts/<lang>/00-verified-lessons.tsv` (23
Kiswahili lines and 5 Nandi lines as of 2026-11-24). That's only a few minutes of audio, so you'll
want to add your own sentences.

💻 Copy the empty template and fill it in, one sentence per row:

```sh
cd research/voices/studio/scripts/sw
cp 10-owner-template.tsv 10-owner-01.tsv
```

Tab-separated, with the header row first:

```
id	text	gloss_en	source
```

| Column | What to put |
| --- | --- |
| `id` | Unique in the language, letters/digits/`.`/`_`/`-`, at most 64 characters, e.g. `sw-own-0001`. **Don't change an id once you've recorded it**: the audio file is named after it |
| `text` | The sentence exactly as you'll read it. No tab and no pipe character (\|) |
| `gloss_en` | The English meaning (optional, can be empty) |
| `source` | `owner`, or a comma-separated list: the content id, then the origin, e.g. `kln-nandi.toiyat,hollis1909` or `kln-nandi.s.owner_0001,owner`. The page shows it as written ("Source: …") |

Lines starting with `#` are comments. Files are read in name order, so `10-owner-*.tsv` comes after
the verified lines. Reload the page to see new lines. A duplicate id, a repeated text or a bad row
is left out and listed under **Script problems** on the page.

Tips for training sentences: 4–15 words, everyday topics, a mix of statements and questions,
numbers written as words, and no rare names. Cover all the sounds of the language. As a rough guide, aim for
**at least 30 minutes, ideally 1–2 hours**, of accepted audio per language. The training task
will set the real target for the base model it picks.

**Nandi: `10-owner-candidates.tsv`** (owner, 2026-11-24) holds 55 lines: 53 sentences from
A. C. Hollis, *The Nandi* (1909; licence row in docs/06) and 2 of your own sentences. Its 274
Hollis **word** lines moved to `20-verify-words.tsv` on 2026-11-24 (same ids, so takes you already
recorded stay tied to them).

**Nandi: `20-verify-words.tsv`** is generated by `cd ml && uv run python -m tamka_ml.units verify
--lang kln-nandi` (and by the Units workflow) from the owner verification file
`content/verify/kln-nandi-words.yaml` (docs/07 → Owner verification file). Don't edit it: change
the verify file and re-run. It lists every word of that file you haven't rejected, in its current
spelling (with your `fix_text` corrections), grouped by topic; the source column ends in
`verified` or `pending` (shown on the page as "Source: …"). Pending words can still be recorded
(fine for voice training, as below). A word you reject leaves the script. A word you correct gets
a new line id (the id comes from the text), so record it again. Once `build-script` puts a
verified word in `00-verified-lessons.tsv` too, it is the same line (same id and text) and the
page shows it once.

Hollis lines (in both files) use the **1909 spellings** (e.g. *pek*, *cheko*). Recording them as
written is fine for voice training: the audio matches the text it's saved with. If you modernise
a word's spelling (in the verify file, or in `/reviewer` and then the nightly export), re-run
`verify` and record the new line. The homographs `ui` "hard" and `ui` "go" share one line: a
repeated text is recorded once.

The `10-owner-*.tsv` files are committed like any other file. If you'd rather keep some lines
private, name the file `*.local.tsv` (e.g. `10-owner-diary.local.tsv`): those are git-ignored.

To regenerate the verified file after the lessons change (it only reads `trust: verified` entries
with a reviewer signature):

```sh
cd research/voices
uv run python -m tamka_voices.studio build-script
```

## 7. See your totals

💻 Run:

```sh
cd research/voices
uv run python -m tamka_voices.studio report          # or: report --json
```

For each language and speaker it prints: accepted lines out of the script, **minutes of speech**
(each accepted take with the silence before and after the speech trimmed) next to the raw
minutes, a bar toward the **20-minute** first goal and the **60-minute** target (owner decision 8),
corpus lines accepted (and how many with your edited text), skipped lines, takes recorded, sample
rates (flagged if they're mixed), and QC warnings on the accepted takes. These are the numbers to
check before anyone plans a training run.

```
Nandi (Kalenjin) (kln-nandi)
  speaker shoman_001
    accepted lines   112 / 3329
    speech minutes   4.1  (silence trimmed; raw 6.0)
    goal 20 min      [######........................]   4.1 / 20 min (21%)
    goal 60 min      [##............................]   4.1 / 60 min (7%)
```

## 8. Where the files are

Everything is under `research/voices/studio/recordings/`, which is **git-ignored**: nothing in it
can be committed by accident, and a test checks that.

```
recordings/<speaker>/consent.json
recordings/<speaker>/<lang>/wav/<id>.wav           the accepted take (16-bit mono PCM WAV)
recordings/<speaker>/<lang>/wav/<id>.take<N>.wav   takes not accepted (yet)
recordings/<speaker>/<lang>/metadata.csv           id|text|normalized_text (LJSpeech style)
recordings/<speaker>/<lang>/takes.jsonl            one record per take or skip
recordings/<speaker>/<lang>/labels.jsonl           corpus lines: your edits, skips and accepts (11)
```

- When you accept a take it becomes `<id>.wav`, and that line's other takes are deleted. Their
  records stay in `takes.jsonl` with `"file": null`.
- `takes.jsonl` holds, for each take: id, take number, text, duration, sample rate, every QC
  metric and warning, `accepted`, timestamp and the mic's name. A skip records the reason.
- In `metadata.csv`, `normalized_text` is the text in NFC with spaces collapsed. Numbers and
  abbreviations are **not** expanded: that needs language rules a native reviewer signs off, and
  it is a to-do before training.

Back the folder up yourself, e.g. to an external drive. It isn't in git.

## 9. Withdraw: delete a speaker

💻 Run:

```sh
cd research/voices
uv run python -m tamka_voices.studio --delete-speaker <speaker>
```

It shows how many files and MB it will delete, asks you to type the speaker's name again, then
deletes `recordings/<speaker>/`: every recording, the metadata and the consent record. Copies you
made yourself (backups) and any voice already trained on the recordings aren't touched. Delete
those separately.

## 10. Publish your word takes in Tamka (R-11)

Owner, 2026-11-25: your studio takes of **words** may be used in the app as native clips, credited
to you. Training (R-09) is separate and unchanged. Takes you don't export stay on your Mac.

💻 1. Export (on your Mac, no network; nothing is uploaded):

```sh
cd research/voices
uv run python -m tamka_voices.studio export-clips --speaker <you> --lang kln-nandi
```

It picks each line's accepted take (or the newest take on disk), maps the line to its word in
`content/lexicon/<lang>.jsonl` (by the script's own reference, else the exact text) and writes
`recordings/<you>/<lang>/clips-export-<date>.zip` (inside the ignored recordings folder; `--out
FILE.zip` to choose another place, never inside the repo). It prints how many word clips it wrote
and every line it left out, with why: sentences, a text that matches several words, a word the
lexicon now spells differently (record it again), a line you skipped, a take that clipped or has
no speech, or one over 15 s. `--dry-run` only prints.

💻 2. Upload: open `/admin/audio` on Tamka → **Import studio recordings** → choose the zip →
**Import**. The first time it asks for your voice consent (tick "Credit me by name"). Words that
already have a reviewer's recording are skipped unless you tick **Replace existing native clips**.
Importing the same zip again changes nothing; a new take of a word replaces your earlier import.
Learners hear a clip once its word is verified. Withdrawing your voice consent (in `/settings`)
deletes the imported clips.

## 11. Corpus lines: Nandi sentences from the USIU corpus (R-13)

Owner, 2026-11-25: 60 minutes each from you and your wife, 20 first. The other scripts hold about
9 minutes, so `scripts/kln-nandi/30-corpus-candidates.tsv` adds **3,000 Kalenjin sentences** from
the USIU-Africa et al. Kalenjin-Kiswahili Parallel Corpus v1.0.0 (CC BY 4.0; attribution and
changes in `NOTICE-USIU-corpus.md` next to it). They are 4-15 words, without digits, deduplicated,
and none is in an eval set, in content/ or in another script. The corpus doesn't say which
Kalenjin dialect a line is, so **GlotLID** ranked them: likely-Nandi first (every one of the 3,000
has Nandi as GlotLID's top label, but it is a guess: you are the real check). The page shows the
Kiswahili side as the meaning and GlotLID's P(Nandi) after the source.

Three actions per line:

| Action | How | What is saved |
| --- | --- | --- |
| **Record** (accept) | <kbd>Space</kbd>, read, <kbd>Space</kbd>, then <kbd>→</kbd> | The take, as for any line; `labels.jsonl` gets an `accept` (a Nandi line, for the classifier) |
| **Edit text, then record** | <kbd>E</kbd> (or **Edit text…**), change the text, **Save text**, then record | Your text (NFC) next to the corpus text in `labels.jsonl`; the page shows both. A take recorded before the edit can't be accepted any more. **Use the corpus text** undoes the edit |
| **Skip** | <kbd>S</kbd>, then a reason: **Not Nandi**, **Wrong** (a typo, or it doesn't match the Kiswahili), **Unnatural** (nobody says it so); a note is optional | The skip, with its label, in `takes.jsonl` and `labels.jsonl` |

`labels.jsonl` (git-ignored, with your recordings) is the training data for a future n-gram
dialect classifier (docs/14 → T7): every skip is a label, every accepted line is a Nandi example,
and every edit is a correction. Nothing in it changes the TSV.

To rebuild the file (only needed if the cap or the rules change; the build is deterministic):

```sh
cd research/voices
uv run --extra corpus python -m tamka_voices.studio build-corpus-script --lang kln-nandi
```

It downloads the pinned zip from Zenodo and GlotLID's `model_v4.ftz` (pinned in `models.lock` →
`text_tools`) into the git-ignored `out/corpus/`, checking both sha256 pins; if the zip doesn't
arrive within 5 minutes or a hash differs it stops and writes nothing. Without the `corpus` extra
(or with `--no-rank`) it writes the lines unranked and says so in the file's header.

**In the app.** `export-clips` (section 10) also exports your accepted corpus takes, as
`sentences`, with the text you read, the corpus text, whether you edited it and the Kiswahili
meaning. Sentences take room, so a big export is split into `...-1.zip`, `...-2.zip`: upload them
one after another on `/admin/audio`. Each sentence becomes a **pending phrase** in the reviewer
desk with your recording attached. It is never verified by the import: it needs the normal review
(two approvals, or a lead's), and the English meaning is a reviewer's TODO.

## 12. A second speaker (your wife)

Her recordings need **her own** consent, not yours. On your Mac, with her at the keyboard:

```sh
cd research/voices
uv run python -m tamka_voices.studio add-speaker --id <her id> --name-on-credit "<her name>"
```

`<her id>` is a short label (a-z, 0-9, - or _), not her name. The command asks her each consent
question (the same as yours: 18 or over and TTS training, required; a voice in the product,
credit by name, sharing the recordings, optional), saves `recordings/<her id>/consent.json` and
records nothing if she says no to a required one. `--name-on-credit` is used only if she ticks
credit (otherwise it asks). She can also give consent on the page: **Speaker → New speaker…**.
Then pick her under **Speaker** to record; the studio refuses takes for a speaker without consent.
`studio report` lists you separately. She withdraws with `--delete-speaker <her id>`.

## How it works

| Part | File |
| --- | --- |
| Server: standard library only, 127.0.0.1 only, Host and Origin checked, listed static files only, takes must be 16-bit PCM mono WAV, at most 30 s and 10 MB | `tamka_voices/studio/server.py`, `wavcheck.py` |
| Recordings folder, consent, takes, accept, metadata, delete | `tamka_voices/studio/store.py` |
| Quality checks (Python; `static/qc.js` gives the same numbers in the browser, and a test compares the two) | `tamka_voices/studio/qc.py` |
| Script loading and the eval-set exclusion | `tamka_voices/studio/scripts.py` |
| The verified-lessons script generator | `tamka_voices/studio/build_script.py` |
| Totals (speech minutes toward 20 and 60) | `tamka_voices/studio/report.py` |
| The corpus script builder (R-13) | `tamka_voices/studio/corpus.py` |
| `add-speaker` (a speaker's own consent in the terminal) | `tamka_voices/studio/speakers.py` |
| The export of word takes for the app (R-11) | `tamka_voices/studio/export_clips.py` |
| The page: HTML, CSS (design tokens from `design/tamka.css`), JS, AudioWorklet recorder with a ScriptProcessor fallback. No CDN, and the CSP blocks any external request | `studio/static/` |

Tests: `cd research/voices && uv run pytest tests/test_studio_*.py` (CI job "Research").
