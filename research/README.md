# research/ — AI experiments that don't ship to learners

This folder is for figuring out the future of Tamka's AI: trying open models, measuring them on
our own verified content, and deciding what is good enough to build on. Nothing here reaches a
learner.

| Folder | What it is | Ships to learners? |
| --- | --- | --- |
| `ml/` | The **production** ML pipeline: the eval harness and leaderboard, the generation CLI, the TTS batch that fills `audio_assets`. Its output is reviewed and served. | Yes, through review |
| `research/` | **Experiments**: model bake-offs, stock-audio listening tests, fine-tuning trials. Output goes to git-ignored `out/` folders and to the owner's ears, never to the database or the bucket. | No |

When an experiment wins, it moves into `ml/` as a normal task (licence row, tests, review flow).

## Rules (same as the rest of the repo)

- **Licences first.** Every model and dataset has a row in
  [`docs/06-ML-AND-EVALS.md` → Licence register](../docs/06-ML-AND-EVALS.md) before it is
  downloaded. Tamka is commercial: a non-commercial licence is a blocker, not a footnote.
- **Only verified content.** Experiments read `content/` and use entries with `trust: verified`
  (signed by a reviewer). Nothing here writes Kenyan-language text.
- **Ask first** before any new model, dataset or paid service (CLAUDE.md).
- **No secrets in code.** Tokens come from the environment (`HF_TOKEN`), never from files in git.
- **Heavy dependencies are optional.** Each project's unit tests run on a laptop without PyTorch
  or a GPU (model calls are mocked); the GPU packages are an extra installed only on the GPU
  machine.

## Projects

| Project | Status | Doc |
| --- | --- | --- |
| [`voices/`](voices/) — "own voices": stock TTS for Kiswahili and Nandi, checked by ASR | Scripts and tests ready; GPU run pending | [`docs/12-OWN-VOICES.md`](../docs/12-OWN-VOICES.md), [ADR 0006](../docs/adr/0006-own-voices-on-rented-gpu.md) |
| [`voices/studio/`](voices/studio/): the owner's local voice recording studio (training data for a future TTS fine-tune) | Ready; the owner records on their Mac | [`voices/studio/README.md`](voices/studio/README.md), [docs/12 → Recording studio](../docs/12-OWN-VOICES.md#recording-studio) |
| `voices/` own-voice pipeline (R-09): dataset → fine-tune Sauti TTS on the owner's recordings → blind listening test, one command on one rented GPU, under the $25 budget ledger | Built and tested on CPU; waits for 20+ minutes of recordings | [`voices/RUNPOD.md`](voices/RUNPOD.md), [docs/12 → Own-voice pipeline](../docs/12-OWN-VOICES.md#own-voice-pipeline-r-09) |
