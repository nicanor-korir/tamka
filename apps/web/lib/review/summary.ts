/** Pure helpers for the review hub (M4-03). */
import type { CardState, ReviewSummary, Strength, WordMemory } from "./types";

/** docs/04 → Derived values. The API decides the band (`strength`); this is how it reads. */
export const STRENGTH_LABEL: Record<Strength, string> = { strong: "Strong", fading: "Fading", weak: "Weak" };

/** Bar and label colour tokens: leaf / amber / clay. Always paired with the text label. */
export const STRENGTH_TONE: Record<Strength, "leaf" | "amber" | "clay"> = { strong: "leaf", fading: "amber", weak: "clay" };

/** Learning-state words read by their state, not a strength band (they aren't forgetting). */
export const STATE_LABEL: Record<Exclude<CardState, "review">, string> = { learning: "Learning", relearning: "Relearning" };
export const LEARNING_TONE = "jacaranda";

export const isLearning = (w: { state: CardState }): boolean => w.state !== "review";

export const wordCount = (n: number): string => `${n} ${n === 1 ? "word" : "words"}`;

export const percent = (r: number): string => `${Math.round(Math.min(Math.max(r, 0), 1) * 100)}%`;

/** Words due at `now`, weakest first (the API already sorts them weakest first). */
export const dueWords = (summary: ReviewSummary, now: Date): WordMemory[] =>
  summary.words.filter((w) => new Date(w.due).getTime() <= now.getTime());

/** Due words split into fading (review state) and still learning (learning / relearning). */
export const dueGroups = (summary: ReviewSummary, now: Date): { fading: WordMemory[]; learning: WordMemory[] } => {
  const due = dueWords(summary, now);
  return { fading: due.filter((w) => !isLearning(w)), learning: due.filter(isLearning) };
};

/** A session holds at most 20 items (docs/05); about 12 s per item, rounded up to whole minutes. */
export const SESSION_MAX = 20;
export const estimateMinutes = (due: number): number => Math.max(1, Math.ceil((Math.min(due, SESSION_MAX) * 12) / 60));

export type HubState = "due" | "clear" | "empty";

/** due: something to review · clear: words exist, none due · empty: no words learned yet. */
export const hubState = (summary: ReviewSummary): HubState =>
  summary.due_now > 0 ? "due" : summary.words.length > 0 ? "clear" : "empty";

export interface DueCopy {
  title: string;
  /** "2 fading · 3 still learning": the parts of `due_now` (zero parts left out). Sums to the nav badge. */
  breakdown: string;
  sub: string;
  /** fading: amber hero · learning: jacaranda hero (nothing is being forgotten). */
  tone: "fading" | "learning";
}

/** "N fading · M still learning", leaving out a zero part. */
export function dueBreakdown(summary: Pick<ReviewSummary, "due_fading" | "due_learning">): string {
  const parts = [];
  if (summary.due_fading > 0) parts.push(`${summary.due_fading} fading`);
  if (summary.due_learning > 0) parts.push(`${summary.due_learning} still learning`);
  return parts.join(" · ");
}

/**
 * The hero's headline and lines for the due state, from the API's counts. One source of truth:
 * any number in the headline is `due_now`, the same as the nav badge (owner decision
 * 2026-11-23); the breakdown line splits it. Only review-state cards are "fading"; learning ones
 * (due minutes after a lesson) just need another go.
 */
export function dueCopy(summary: Pick<ReviewSummary, "due_now" | "due_fading" | "due_learning">): DueCopy {
  const { due_now, due_fading: fading, due_learning: learning } = summary;
  const minutes = estimateMinutes(due_now);
  const breakdown = dueBreakdown(summary);
  if (fading === 0) {
    const one = learning === 1;
    return {
      title: "Still learning: practise again",
      breakdown,
      sub: `${wordCount(learning)} ${one ? "needs" : "need"} another go before ${one ? "it sticks" : "they stick"}. It takes about ${minutes} ${minutes === 1 ? "minute" : "minutes"}.`,
      tone: "learning",
    };
  }
  const title = learning === 0 ? `${wordCount(due_now)} ${due_now === 1 ? "is" : "are"} fading` : `${wordCount(due_now)} to review`;
  const sub = `A ${minutes}-minute review now keeps ${due_now === 1 ? "it" : "them"} from slipping away.`;
  return { title, breakdown, sub, tone: "fading" };
}

/**
 * The word the "Why now?" chart opens on: the weakest fading word, else the weakest due word, else
 * the weakest word.
 */
export const defaultWord = (summary: ReviewSummary, now: Date): WordMemory | null => {
  const { fading, learning } = dueGroups(summary, now);
  return fading[0] ?? learning[0] ?? summary.words[0] ?? null;
};

/** "10 minutes", "3 hours", "1 day", "4 days" (rounded; at least 1 of the unit). */
export function formatInterval(days: number): string {
  const unit = (n: number, one: string) => `${n} ${n === 1 ? one : `${one}s`}`;
  if (Math.round(days * 1440) < 60) return unit(Math.max(1, Math.round(days * 1440)), "minute");
  if (Math.round(days * 24) < 24) return unit(Math.round(days * 24), "hour");
  return unit(Math.max(1, Math.round(days)), "day");
}
