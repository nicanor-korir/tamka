/**
 * Syncing the offline queue (M7-02). Runs on app load and on every `online` event (started by
 * components/OfflineSync.tsx on /learn, loaded lazily), and from the player before it posts a new answer
 * while older ones still wait, so the server sees them in order.
 *
 * Each queued attempt goes to POST /attempts with the body it was queued with; the server
 * re-grades it and logs its own verdict (CLAUDE.md rule 8); the provisional verdict was never
 * stored. Then the completion goes to POST /lessons/{id}/complete. Its lesson_session_id is valid
 * for 24 h: a completion queued longer than that is rejected (400 invalid_lesson_session) and
 * dropped, though the attempts before it are still logged.
 */
import { completeLesson, postAttempt } from "@/lib/lesson/api";
import type { CompleteResult } from "@/lib/lesson/types";
import { defaultStore, flushQueue, type FlushResult, type QueueStore, type QueuedEntry } from "./queue";

/** Fired on window when a queued completion has synced (or was rejected: `result` null). */
import { LESSON_SYNCED_EVENT } from "./flags";

export { LESSON_SYNCED_EVENT };

export interface LessonSyncedDetail {
  lessonId: string;
  result: CompleteResult | null;
}

/** Sends one queued entry, labelled `client: "offline_sync"` for the product analytics (M7-03). */
export function sendEntry(entry: QueuedEntry): Promise<unknown> {
  if (entry.kind === "attempt") {
    const { context, ...attempt } = entry.body;
    return postAttempt({ ...attempt, client: "offline_sync" }, context);
  }
  const { lesson_id, ...body } = entry.body;
  return completeLesson(lesson_id, { ...body, client: "offline_sync" });
}

function announce(lessonId: string, result: CompleteResult | null): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent<LessonSyncedDetail>(LESSON_SYNCED_EVENT, { detail: { lessonId, result } }));
}

const hooks = {
  onSent: (entry: QueuedEntry, response: unknown) => {
    if (entry.kind === "complete") announce(entry.body.lesson_id, response as CompleteResult);
  },
  onDropped: (entry: QueuedEntry, error: unknown) => {
    // Logged once: the entry is gone after this.
    console.warn(`Tamka: the server rejected a queued ${entry.kind === "attempt" ? "answer" : "lesson completion"}; dropping it.`, error);
    if (entry.kind === "complete") announce(entry.body.lesson_id, null);
  },
};

let running: Promise<FlushResult> | null = null;

/**
 * Flushes the queue once at a time in this tab, and across tabs when the browser has Web Locks
 * (two tabs replaying the same queue would log answers twice).
 */
export function syncNow(store: QueueStore = defaultStore()): Promise<FlushResult> {
  running ??= (async () => {
    try {
      const run = () => flushQueue(store, sendEntry, hooks);
      const locks = typeof navigator === "undefined" ? undefined : navigator.locks;
      return locks ? await locks.request("tamka-offline-sync", run) : await run();
    } finally {
      running = null;
    }
  })();
  return running;
}

/** How many entries still wait to sync. */
export async function pendingCount(store: QueueStore = defaultStore()): Promise<number> {
  return (await store.list()).length;
}

/** Flush now and whenever the browser comes back online. Returns a stop function. */
export function startSync(): () => void {
  const flush = () => void syncNow().catch(() => undefined);
  window.addEventListener("online", flush);
  if (navigator.onLine !== false) flush();
  return () => window.removeEventListener("online", flush);
}
