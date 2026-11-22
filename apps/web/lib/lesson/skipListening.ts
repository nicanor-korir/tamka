/**
 * "Can't listen now" (M2-05): skip listening items for 15 minutes. The until-timestamp lives in
 * localStorage so it survives a reload; storage can be unavailable (private mode, blocked site
 * data), in which case the skip only lasts for this page.
 */

export const SKIP_LISTENING_KEY = "tamka.skipListeningUntil";
export const SKIP_LISTENING_MS = 15 * 60 * 1000;

/** True while a stored skip is still running. */
export function isListeningSkipped(now: number, storage: Pick<Storage, "getItem"> | null = safeStorage()): boolean {
  try {
    const until = Number(storage?.getItem(SKIP_LISTENING_KEY));
    return Number.isFinite(until) && until > now;
  } catch {
    return false;
  }
}

/** Starts (or restarts) the 15-minute skip; returns the until-timestamp. */
export function skipListening(now: number, storage: Pick<Storage, "setItem"> | null = safeStorage()): number {
  const until = now + SKIP_LISTENING_MS;
  try {
    storage?.setItem(SKIP_LISTENING_KEY, String(until));
  } catch {
    // Not persisted; the reducer still drops listening items for this lesson.
  }
  return until;
}

function safeStorage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}
