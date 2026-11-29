# ADR 0008 — Experiment tracking: lock files are the record, MLflow (local) compares runs

**Status:** accepted (owner, 2026-11-25; decision 13 of [docs/14](../14-ML-PIPELINE-PLAN.md#owner-decisions-2026-11-25)) · **Date:** 2026-11-25

## Context

[docs/06 §7](../06-ML-AND-EVALS.md#7-experiment-hygiene) said "choose MLflow or Weights & Biases in M6 and record it in an ADR". No choice was ever written down. Meanwhile the repo grew its own record of every run:

- **Model pins:** `research/voices/models.lock` and `ml/tamka_ml/tts/kakara.lock.json` hold the revision and sha256 of every file, plus each model's licence and approval status.
- **Data:** every dataset build writes a data card with every clip's sha256 (`research/voices/tamka_voices/dataset.py`).
- **Runs:** each fine-tune writes `run.json`, `metrics.jsonl`, `train.log` and a model card (`research/voices/tamka_voices/finetune.py`). Each eval run is an immutable JSON in `evals/results/` with its git sha and config hash.
- **Budget:** `research/voices/budget.json` holds the GPU spend.

The ML plan ([docs/14](../14-ML-PIPELINE-PLAN.md)) adds several runs per model (smoke, two voices, Sauti for Nandi, an MT LoRA), and comparing their curves by hand is slow. The owner's voices and recordings must never leave his machines (decision 12).

## Decision

1. **The lock files, data cards, run files and `evals/results/` stay the source of truth.** A model is approved, pinned and released only through them, as today. Nothing reads MLflow to decide anything.
2. **MLflow is added for comparison only**, with a **local file store** on the owner's Mac (`research/voices/out/mlruns/`, git-ignored like the rest of `out/`). After each pod run is copied back, the run's `metrics.jsonl` and `run.json` are imported, so runs can be compared side by side in `mlflow ui` (bound to `127.0.0.1`).
3. **Never remote.** No MLflow tracking server, no Databricks, no Weights & Biases, no other hosted tracker. Artifacts are never logged to MLflow: weights and audio stay where they are, and MLflow holds only parameters, metrics and paths.
4. **Licence:** MLflow is Apache-2.0 (row in [docs/06 → Licence register](../06-ML-AND-EVALS.md#2-licence-register-keep-up-to-date-claudemd-rule-6)). It joins the `research/voices` dev tools when the import task is built. It is not part of this ADR's change, which is docs only.

## Consequences

- Run comparison gets a UI without moving any data off the Mac. If MLflow disappears, nothing is lost: every number is still in the run files.
- The import is a small task (read `metrics.jsonl`, log it to a local run), done the first time there are two runs to compare (docs/14, week 3).
- If a speaker withdraws consent, `studio --delete-speaker` deletes the recordings and trained voices. The MLflow run entries for that speaker are deleted with them: the import tags each run with its speaker id so they can be found.
