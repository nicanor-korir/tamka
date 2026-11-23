import type { LexemeMemory, ReviewSummary, WordMemory } from "@/lib/review/types";

/** Shapes mirror docs/05 → Reviews (FSRS). Texts come from content/lexicon/ki.jsonl. */
export const NOW = new Date("2026-11-22T09:00:00Z");
const days = (n: number) => new Date(NOW.getTime() + n * 86_400_000).toISOString();

export const word = (
  id: string,
  text: string,
  gloss_en: string,
  retrievability: number,
  strength: WordMemory["strength"],
  dueInDays: number,
  state: WordMemory["state"] = "review",
): WordMemory => ({
  lexeme: { id, text, gloss_en },
  retrievability,
  strength,
  state,
  due: days(dueInDays),
});

export const weak = word("ki.ni_wega", "Nĩ wega", "thank you", 0.42, "weak", -2);
export const fading = word("ki.wi_mwega", "Wĩ mwega?", "Are you well?", 0.71, "fading", -1);
export const strong = word("ki.tigwo_na_wega", "Tigwo na wega", "goodbye (stay well)", 0.93, "strong", 3);
/** Just practised in a lesson: due 10 minutes later, still in its learning steps. */
export const learning = word("ki.ii", "Ĩĩ", "yes", 1, "strong", -0.001, "learning");
/** Missed in a review: back in a relearning step. */
export const relearning = word("ki.aca", "Aca", "no", 0.55, "weak", -0.002, "relearning");

export const summary = (over: Partial<ReviewSummary> = {}): ReviewSummary => ({
  due_now: 2,
  due_fading: 2,
  due_learning: 0,
  due_tomorrow: 0,
  due_week: 1,
  words: [weak, fading, strong],
  ...over,
});

export const memory = (over: Partial<LexemeMemory> = {}): LexemeMemory => {
  const start = NOW.getTime() - 10 * 86_400_000;
  const end = NOW.getTime() + 8 * 86_400_000;
  const curve = Array.from({ length: 25 }, (_, i) => {
    const t = start + ((end - start) * i) / 24;
    const elapsed = (t - start) / 86_400_000;
    return { t: new Date(t).toISOString(), r: Math.round(Math.pow(1 + elapsed / 50, -2) * 10000) / 10000 };
  });
  return {
    lexeme: { id: "ki.wi_mwega", text: "Wĩ mwega?", gloss_en: "Are you well?" },
    state: "review",
    curve,
    reviews: [
      { at: new Date(start - 3 * 86_400_000).toISOString(), rating: 3 },
      { at: new Date(start).toISOString(), rating: 3 },
    ],
    due: days(-1),
    retrievability: 0.71,
    target: 0.9,
    forecast: null,
    ...over,
  };
};

/** A learning card practised 10 minutes ago: flat curve, and the forecast after one more good answer. */
export const learningMemory = (over: Partial<LexemeMemory> = {}): LexemeMemory => {
  const last = NOW.getTime() - 10 * 60_000;
  const curve = Array.from({ length: 25 }, (_, i) => ({ t: new Date(last + i * 60_000).toISOString(), r: 1 }));
  const interval = 2.4;
  const forecastCurve = Array.from({ length: 25 }, (_, i) => {
    const elapsed = (2 * interval * i) / 24;
    return { t: new Date(NOW.getTime() + elapsed * 86_400_000).toISOString(), r: Math.round(Math.pow(1 + elapsed / 10, -2) * 10000) / 10000 };
  });
  return {
    lexeme: learning.lexeme,
    state: "learning",
    curve,
    reviews: [{ at: new Date(last).toISOString(), rating: 3 }],
    due: new Date(NOW.getTime() - 60_000).toISOString(),
    retrievability: 1,
    target: 0.9,
    forecast: { interval_days: interval, due: days(interval), curve: forecastCurve },
    ...over,
  };
};
