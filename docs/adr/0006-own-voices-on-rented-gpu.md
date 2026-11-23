# ADR 0006 — Own voices: open commercial models, research on a rented GPU

**Status:** accepted · **Date:** 2026-11-23

## Context

Tamka is commercial. Its synthetic voices (MMS-TTS) and its translator (NLLB) are Meta models
under CC BY-NC 4.0, which forbids commercial use. Open, commercially licensed alternatives now
exist for two of our languages: Kakara for Kalenjin (Apache-2.0) and Sauti TTS for Swahili
(CC BY 4.0). Whisper large-v3 (Apache-2.0) can check their output.

The owner's machine is a 2019 Intel MacBook Pro with no NVIDIA GPU. PyTorch hasn't published a
macOS x86_64 wheel since 2.2.2; Sauti TTS needs torch ≥ 2.5 and a CUDA GPU (about 10 GB VRAM).

## Decision

- **Models.** Kakara for Nandi, Sauti TTS for Kiswahili (and Sheng later), Whisper large-v3 as the
  checker. Owner-approved on 2026-11-23, each with a licence-register row and a pinned revision in
  `research/voices/models.lock` before any download. Sauti ASR was approved too but is blocked:
  its card has no licence text. The Descript audio codec that Dia needs waits for the owner's OK.
- **Research, not product.** The work lives in a new top-level `research/` folder
  (`research/voices`), separate from the production pipeline in `ml/`. Nothing in `research/`
  reaches learners, the database or the bucket; outputs go to git-ignored `out/` folders.
- **Mac/GPU split.** The Mac does repo work, scripts and unit tests; every model call is mocked,
  and the GPU packages (torch, transformers, onnxruntime, dia-infer) are an optional `gpu` extra.
  All downloads and inference run on **one rented GPU machine** (Runpod), reached over SSH
  (`GPU_SSH` in the local `.env`), with a hard cap of **$25** for the first task. The pod is
  stopped as soon as the outputs are copied back.
- **Measure, then listen.** Each verified word and sentence gets a stock clip; Whisper's CER ranks
  the Kiswahili clips; the owner listens to everything on a self-contained `listen.html` and saves
  notes as CSV. Nandi has no Kalenjin recogniser yet, so its transcripts are never shown as a
  score. No fine-tuning in this task.

## Consequences

- MMS-TTS and NLLB stay in place, marked "non-commercial - to be replaced", until a replacement
  wins; docs/12 lists every place that uses them.
- Results depend on a machine we don't keep: `models.lock` pins revisions and records file
  hashes, `uv.lock` pins the Python stack (torch 2.13 as dia-infer tested, CUDA 13), and the
  scripts are re-runnable, so a later run on any CUDA 13 GPU gives comparable clips.
- CI runs the research unit tests without GPU dependencies (job "Research").
- Moving a winner into the product is a normal `ml/` task: review flow, Opus encoding, the
  "Synthetic voice" label, and credits for CC BY models in the app.
