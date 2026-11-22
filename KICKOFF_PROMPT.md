# Kickoff prompt for Claude Code

Put this kit's files at the root of an empty git repository, open Claude Code there, and paste the prompt below. After that, start each later session with the short "Continue" prompt at the bottom.

---

## First session

```
You are setting up Tamka, a voice-first language-learning web app for Kenyan
languages. Everything you need is in this repo's docs.

1. Read CLAUDE.md, then docs/01-PRD.md, docs/02-MVP-PLAN.md and
   docs/03-ARCHITECTURE.md. Skim the other docs so you know where things are.
2. Summarise back to me in under 15 lines: the MVP scope, the milestones,
   and any contradictions or open questions you found in the docs.
3. Then start Milestone M0 (Foundations). Work through its tasks in order.
   For each task:
   - create a branch named after the task ID (e.g. feat/M0-01-monorepo),
   - implement it with tests,
   - run the checks listed in CLAUDE.md,
   - tick the task in docs/02-MVP-PLAN.md and note anything you changed.
4. Stop when M0's Definition of Done passes, and give me a short report:
   what works, how to run it, what's next.

Rules: follow CLAUDE.md strictly. Don't invent Kenyan-language content;
use only what's in content/, and mark anything new as pending_review.
Ask me before adding paid services, new datasets or new models.
```

---

## Every later session

```
Continue the Tamka MVP. Read CLAUDE.md and docs/02-MVP-PLAN.md, find the first
unticked task in the current milestone, and carry on. Stop at the end of the
milestone (or if you're blocked) and report: done, how to verify, next.
```

---

## Useful one-off prompts

- **Audit:** "Check the repo against docs/02-MVP-PLAN.md. List every acceptance criterion that isn't met yet, with the file or test that proves each one is met."
- **Design pass:** "Compare the lesson player with design/SCREENS.md (Lesson, Type, Match, Complete). Fix visual and accessibility differences. Use tokens only."
- **Evals:** "Run the eval harness on the sample sets, add the results to apps/web's model-quality page and explain the numbers to me."
- **Content:** "Validate content/, report schema errors and any item that isn't NFC-normalised, and fix them."
