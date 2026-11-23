/**
 * Signing out on a shared device (owner decision 2026-11-23, raised by M7-02). Loaded on demand
 * when the learner presses "Sign out" (components/SignOut.tsx), never by the lesson route.
 *
 * 1. `pendingBeforeSignOut`: send what the offline queue still holds (with the learner's session,
 *    so it's saved to their account), then report what couldn't be sent.
 * 2. The learner confirms discarding that, if anything is left (the component asks).
 * 3. `signOutAndClear`: POST /auth/logout, and only once the server has signed the learner out,
 *    delete everything Tamka keeps for offline use on this device: the queue (IndexedDB), the
 *    service worker's caches (lesson pages, answer keys, audio, scripts) and the lesson results in
 *    sessionStorage. If the server can't be reached nothing is deleted: the learner is still
 *    signed in (the session cookie is httpOnly, only the server can clear it), so their queued
 *    answers can still sync later.
 *
 * Kept: the theme choice (a device preference, not learner data). docs/09 → On the device.
 */
import { API_BASE, APP_VERSION_HEADER, CSRF_COOKIE, asApiError, readCookie } from "@/lib/api/client";
import { resultKey } from "@/lib/lesson/result";
import { SKIP_LISTENING_KEY } from "@/lib/lesson/skipListening";
import { defaultStore, type QueueStore } from "./queue";
import { syncNow } from "./sync";

export interface Pending {
  /** Answers not yet on the server. */
  answers: number;
  /** Finished lessons whose completion isn't on the server yet. */
  completions: number;
}

export const nothingPending = (p: Pending): boolean => p.answers === 0 && p.completions === 0;

async function countPending(store: QueueStore): Promise<Pending> {
  const rows = await store.list();
  const answers = rows.filter((r) => r.entry.kind === "attempt").length;
  return { answers, completions: rows.length - answers };
}

/** Tries to send the queue first; returns what is still unsent. */
export async function pendingBeforeSignOut(store: QueueStore = defaultStore(), sync: (store: QueueStore) => Promise<unknown> = syncNow): Promise<Pending> {
  let pending: Pending;
  try {
    pending = await countPending(store);
  } catch {
    return { answers: 0, completions: 0 }; // no IndexedDB here: nothing was ever queued
  }
  if (nothingPending(pending)) return pending;
  await sync(store).catch(() => undefined);
  return countPending(store);
}

/** "3 unsynced answers", "1 unsynced answer and 1 lesson result", "2 lesson results". */
export function describePending({ answers, completions }: Pending): string {
  const parts: string[] = [];
  if (answers > 0) parts.push(`${answers} unsynced ${answers === 1 ? "answer" : "answers"}`);
  if (completions > 0) parts.push(`${completions} ${answers > 0 ? "" : "unsynced "}lesson ${completions === 1 ? "result" : "results"}`);
  return parts.join(" and ");
}

const TAMKA_CACHE = /^tamka-/;

/** Deletes the service worker's caches (every `tamka-*` Cache Storage entry). */
export async function clearOfflineCaches(storage: CacheStorage | undefined = typeof caches === "undefined" ? undefined : caches): Promise<void> {
  if (!storage) return;
  const names = (await storage.keys()).filter((name) => TAMKA_CACHE.test(name));
  await Promise.all(names.map((name) => storage.delete(name)));
}

/** Lesson results (sessionStorage) and the "Can't listen now" skip (localStorage). Not the theme. */
export function clearLessonStorage(): void {
  const resultPrefix = resultKey("");
  for (const [storage, drop] of [
    [() => sessionStorage, (k: string) => k.startsWith(resultPrefix)],
    [() => localStorage, (k: string) => k === SKIP_LISTENING_KEY],
  ] as const) {
    try {
      const s = storage();
      const keys = Array.from({ length: s.length }, (_, i) => s.key(i)).filter((k): k is string => k !== null && drop(k));
      for (const k of keys) s.removeItem(k);
    } catch {
      // Storage blocked: nothing was stored there either.
    }
  }
}

export interface SignOutDeps {
  logout: () => Promise<unknown>;
  store: QueueStore;
  clearCaches: () => Promise<void>;
  clearStorage: () => void;
}

/** POST /auth/logout with the CSRF header. Not postJson: that would start a guest session when the
 * CSRF cookie is missing, and retry as a guest on 403. */
export async function logout(): Promise<void> {
  const res = await fetch(`${API_BASE}/auth/logout`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "X-CSRF-Token": readCookie(CSRF_COOKIE) ?? "", "X-App-Version": APP_VERSION_HEADER },
  });
  if (!res.ok) throw await asApiError(res);
}

const defaults = (): SignOutDeps => ({
  logout,
  store: defaultStore(),
  clearCaches: () => clearOfflineCaches(),
  clearStorage: clearLessonStorage,
});

/**
 * Signs out on the server, then wipes this device's offline data. Throws (and wipes nothing) when
 * the server can't be reached or refuses. Holds the sync lock across both steps where the browser
 * has Web Locks, so another tab can't replay the queue in between.
 */
export async function signOutAndClear(deps: Partial<SignOutDeps> = {}): Promise<void> {
  const { logout, store, clearCaches, clearStorage } = { ...defaults(), ...deps };
  const run = async () => {
    await logout();
    await Promise.allSettled([store.clear(), clearCaches()]);
    clearStorage();
  };
  const locks = typeof navigator === "undefined" ? undefined : navigator.locks;
  if (locks) await locks.request("tamka-offline-sync", run);
  else await run();
}
