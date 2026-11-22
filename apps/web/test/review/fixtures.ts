import type { LexemeMemory, ReviewSummary, WordMemory } from "@/lib/review/types";

/** Shapes mirror docs/05 → Reviews (FSRS). Texts come from content/ki/unit-01-greetings.json. */
export const NOW = new Date("2026-11-22T09:00:00Z");
const days = (n: number) => new Date(NOW.getTime() + n * 86_400_000).toISOString();

export const word = (id: string, text: string, gloss_en: string, retrievability: number, strength: WordMemory["strength"], dueInDays: number): WordMemory => ({
  lexeme: { id, text, gloss_en },
  retrievability,
  strength,
  due: days(dueInDays),
});

export const weak = word("ki.ni_wega", "Nĩ wega", "thank you", 0.42, "weak", -2);
export const fading = word("ki.wi_mwega", "Wĩ mwega?", "Are you well?", 0.71, "fading", -1);
export const strong = word("ki.tigwo_na_wega", "Tigwo na wega", "goodbye (stay well)", 0.93, "strong", 3);

export const summary = (over: Partial<ReviewSummary> = {}): ReviewSummary => ({
  due_now: 2,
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
    curve,
    reviews: [
      { at: new Date(start - 3 * 86_400_000).toISOString(), rating: 3 },
      { at: new Date(start).toISOString(), rating: 3 },
    ],
    due: days(-1),
    retrievability: 0.71,
    target: 0.9,
    ...over,
  };
};
