# 30-corpus-candidates.tsv: source, licence and changes

**Source.** "Parallel Corpora for Kiswahili and Kidaw'ida, Kalenjin and Dholuo" v1.0.0, by United
States International University Africa, Kabarak University and Maseno University, funded by the
Lacuna Fund. Zenodo: https://doi.org/10.5281/zenodo.13355021 (record licence: **CC BY 4.0**,
https://creativecommons.org/licenses/by/4.0/). File used: `Kalenjin-Kiswahili-Parallel-Corpus.csv`
from the v1.0.0 zip (SHA-256 95708accbd14717624f81135e1a2fc04db42a0a047008660a915d3058d823341),
the same file as the public held-out eval set (`evals/sets/sw-kln/NOTICE.md`).

**Use.** Recording script for the voice studio (owner decisions 5 and 8, 2026-11-25): the owner
and his wife read these lines to build Nandi TTS training data. Training on the corpus is approved
with attribution; every line in any eval set is left out.

**Changes made by Tamka** (`research/voices/tamka_voices/studio/corpus.py`,
`python -m tamka_voices.studio build-corpus-script --lang kln-nandi`):

- rows that were not valid UTF-8 were dropped, not re-encoded; whitespace collapsed, text NFC;
- kept: Kalenjin sentences of 4-15 words (a word has at least one letter), without digits;
- deduplicated exactly and on a normalised form (case-folded, no punctuation); the Kiswahili
  sides of a repeated sentence are joined with " / " (at most two);
- left out: every text in an eval set (`evals/sets/**`, `evals/private/**`, either side of a
  pair), in `content/` or in another studio script;
- ranked by GlotLID v4 (`cis-lmu/glotlid`, Apache-2.0) P(Nandi, `niq_Latn`), highest first, and
  capped at the first 3,000 lines; the score is the last column.

The Kalenjin text is otherwise as published. The corpus does not record the dialect: GlotLID's
score is a guess. A speaker who skips a line as "not Nandi", "wrong" or "unnatural", or edits
its text, does so in the studio; those labels and edits stay with the recordings (git-ignored)
and never change this file.

Built on 2026-11-29: 35,037 pairs → 22,616 candidate sentences, 5,191 with Nandi as GlotLID's top
label; the 3,000 lines in the file all have Nandi as the top label.
