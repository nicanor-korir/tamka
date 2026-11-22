# ADR 0003 — FSRS for spaced repetition

**Status:** accepted · **Date:** 2026-11-22

## Context

We need a review scheduler that works on day one and can be improved with data later. The options were SM-2, Duolingo-style half-life regression (HLR) and FSRS.

## Decision

- Use **FSRS**, via the `fsrs` Python package. It models difficulty, stability and retrievability per card, with trainable parameters, and it has open benchmarks.
- One card per (user, lexeme). Desired retention defaults to 0.9 and is configurable.
- Map attempts to ratings:
  - incorrect → Again;
  - almost or hint used → Hard;
  - correct → Good;
  - fast correct → Easy.
- Log every review (`review_logs`), so we can:
  1. optimise FSRS parameters per language once there are more than 1,000 reviews;
  2. benchmark HLR and our own learner model (v3) offline with AUC and log-loss on held-out logs.

## Consequences

- Scheduling is good enough at launch, and the comparison of learner models is ready for the portfolio.
- Retrievability gives the UI "memory strength" for free.
