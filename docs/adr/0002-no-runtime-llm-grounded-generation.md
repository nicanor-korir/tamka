# ADR 0002 — No runtime LLM in learner flows; grounded offline generation

**Status:** accepted · **Date:** 2026-11-22

## Context

LLMs make up words and grammar in low-resource languages. Gĩkũyũ and Nandi are much weaker than Kiswahili, and Sheng changes month to month. Showing unchecked output to learners would teach errors and damage trust, which is the product's main differentiator.

## Decision

1. In the MVP, no learner request calls a generative model. Lessons serve only reviewed items.
2. AI is used **offline**:
   - to draft exercises, grounded with RAG over the verified lexicon and parallel examples;
   - to check drafts automatically: lexicon coverage, back-translation chrF++ and model confidence;
   - to evaluate candidate systems on frozen test sets.
3. Each draft stores its provenance: system id, model version, prompt template hash, retrieved lexeme ids, check scores and seed.
4. Drafts that pass go to native review. Two approvals verify an item.
5. Live generation (Talk with Tamka, v2) will be constrained in three ways:
   - by level and lexicon (retrieved vocabulary plus a system prompt);
   - by a post-hoc lexicon-coverage check that blocks or flags unknown words;
   - by a visible "AI" badge and a report button.

## Consequences

- Serving is cheap, fast and safe. Content volume grows only as fast as review capacity, and that's acceptable.
- The ML work shows up as measurable artifacts (eval runs, pass and reject rates, reviewer agreement), which is good for the portfolio.
