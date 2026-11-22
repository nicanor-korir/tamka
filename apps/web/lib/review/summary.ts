/** Pure helpers for the review hub (M4-03). */
import type { ReviewSummary, Strength, WordMemory } from "./types";

/** docs/04 → Derived values. The API decides the band (`strength`); this is how it reads. */
export const STRENGTH_LABEL: Record<Strength, string> = { strong: "Strong", fading: "Fading", weak: "Weak" };

/** Bar and label colour tokens: leaf / amber / clay. Always paired with the text label. */
export const STRENGTH_TONE: Record<Strength, "leaf" | "amber" | "clay"> = { strong: "leaf", fading: "amber", weak: "clay" };

export const wordCount = (n: number): string => `${n} ${n === 1 ? "word" : "words"}`;

export const percent = (r: number): string => `${Math.round(Math.min(Math.max(r, 0), 1) * 100)}%`;

/** Words due at `now`, weakest first (the API already sorts them weakest first). */
export const dueWords = (summary: ReviewSummary, now: Date): WordMemory[] =>
  summary.words.filter((w) => new Date(w.due).getTime() <= now.getTime());

/** A session holds at most 20 items (docs/05); about 12 s per item, rounded up to whole minutes. */
export const SESSION_MAX = 20;
export const estimateMinutes = (due: number): number => Math.max(1, Math.ceil((Math.min(due, SESSION_MAX) * 12) / 60));

export type HubState = "due" | "clear" | "empty";

/** due: something to review · clear: words exist, none due · empty: no words learned yet. */
export const hubState = (summary: ReviewSummary): HubState =>
  summary.due_now > 0 ? "due" : summary.words.length > 0 ? "clear" : "empty";

/** The word the "Why now?" chart opens on: the weakest due word, else the weakest word. */
export const defaultWord = (summary: ReviewSummary, now: Date): WordMemory | null => dueWords(summary, now)[0] ?? summary.words[0] ?? null;
