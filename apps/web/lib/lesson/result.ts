/**
 * Hands the lesson-complete numbers from the player to /lesson/[id]/done. sessionStorage keeps
 * them for this tab only; the done page falls back to a "nothing to show" state without them.
 */
import type { CompleteResult } from "./types";

export interface StoredResult {
  lessonId: string;
  lang: string;
  title: string;
  result: CompleteResult;
}

export const resultKey = (lessonId: string): string => `tamka.lessonResult.${lessonId}`;

export function saveResult(stored: StoredResult): void {
  try {
    sessionStorage.setItem(resultKey(stored.lessonId), JSON.stringify(stored));
  } catch {
    // Storage unavailable: the done page shows its fallback.
  }
}

export function readResultRaw(lessonId: string): string | null {
  try {
    return sessionStorage.getItem(resultKey(lessonId));
  } catch {
    return null;
  }
}

export function parseResult(raw: string | null, lessonId: string): StoredResult | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as StoredResult;
    return parsed.lessonId === lessonId && typeof parsed.result?.xp === "number" ? parsed : null;
  } catch {
    return null;
  }
}

/** "5:40" for 340 000 ms. */
export function formatDuration(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

/** "today", "tomorrow", "in 3 days" (calendar days in the learner's time zone). */
export function formatNextReview(iso: string, now: Date): string {
  const due = new Date(iso);
  if (Number.isNaN(due.getTime())) return "";
  const day = (d: Date) => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
  const days = Math.round((day(due) - day(now)) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "tomorrow";
  return `in ${days} days`;
}
