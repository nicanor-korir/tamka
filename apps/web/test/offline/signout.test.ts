/**
 * Signing out on a shared device (owner decision 2026-11-23): queued answers are sent first, and
 * only once the server has signed the learner out are the queue, the lesson caches and the lesson
 * results deleted from the device.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { THEME_STORAGE_KEY } from "@/components/theme";
import { ApiError } from "@/lib/api/client";
import { resultKey } from "@/lib/lesson/result";
import { SKIP_LISTENING_KEY } from "@/lib/lesson/skipListening";
import { memoryStore, type QueuedEntry } from "@/lib/offline/queue";
import { clearLessonStorage, clearOfflineCaches, describePending, logout, pendingBeforeSignOut, signOutAndClear } from "@/lib/offline/signout";

const attempt = (item: string): QueuedEntry => ({
  kind: "attempt",
  queuedAt: 1,
  body: {
    item_id: item,
    item_revision: 1,
    answer: { choice: 1 },
    latency_ms: 900,
    hints_used: 0,
    client_ts: "2026-11-23T08:00:00.000Z",
    idempotency_key: "6f1c9a52-3d0e-4c4b-9a57-0b8f6c2e1d44",
    context: "lesson",
  },
});
const completion: QueuedEntry = { kind: "complete", queuedAt: 2, body: { lesson_id: "sw.u01.l01", duration_ms: 1, lesson_session_id: "t" } };

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
  localStorage.clear();
  document.cookie = "tamka_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("pendingBeforeSignOut", () => {
  it("doesn't sync an empty queue", async () => {
    const sync = vi.fn();
    expect(await pendingBeforeSignOut(memoryStore(), sync)).toEqual({ answers: 0, completions: 0 });
    expect(sync).not.toHaveBeenCalled();
  });

  it("sends the queue first and reports nothing left when it all went", async () => {
    const store = memoryStore();
    await store.add(attempt("i1"));
    await store.add(completion);
    const sync = vi.fn(async () => {
      for (const { id } of await store.list()) await store.remove(id);
    });
    expect(await pendingBeforeSignOut(store, sync)).toEqual({ answers: 0, completions: 0 });
    expect(sync).toHaveBeenCalledTimes(1);
  });

  it("reports what is still unsent when the sync fails", async () => {
    const store = memoryStore();
    await store.add(attempt("i1"));
    await store.add(attempt("i2"));
    await store.add(completion);
    const sync = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    expect(await pendingBeforeSignOut(store, sync)).toEqual({ answers: 2, completions: 1 });
  });
});

describe("describePending", () => {
  it("words the confirm question", () => {
    expect(describePending({ answers: 1, completions: 0 })).toBe("1 unsynced answer");
    expect(describePending({ answers: 3, completions: 1 })).toBe("3 unsynced answers and 1 lesson result");
    expect(describePending({ answers: 0, completions: 2 })).toBe("2 unsynced lesson results");
  });
});

describe("clearOfflineCaches", () => {
  it("deletes every tamka-* cache and nothing else", async () => {
    const names = ["tamka-static-v1", "tamka-pages-v1", "tamka-api-v1", "tamka-audio-v1", "other-app"];
    const deleted: string[] = [];
    const storage = {
      keys: async () => names,
      delete: async (name: string) => (deleted.push(name), true),
    } as unknown as CacheStorage;
    await clearOfflineCaches(storage);
    expect(deleted.sort()).toEqual(["tamka-api-v1", "tamka-audio-v1", "tamka-pages-v1", "tamka-static-v1"]);
  });

  it("does nothing without Cache Storage", async () => {
    await expect(clearOfflineCaches(undefined)).resolves.toBeUndefined();
  });
});

describe("clearLessonStorage", () => {
  it("removes lesson results and the listening skip, keeps the theme", () => {
    sessionStorage.setItem(resultKey("sw.u01.l01"), "{}");
    sessionStorage.setItem(resultKey("ki.u01.l02"), "{}");
    sessionStorage.setItem("unrelated", "1");
    localStorage.setItem(SKIP_LISTENING_KEY, "123");
    localStorage.setItem(THEME_STORAGE_KEY, "dark");
    clearLessonStorage();
    expect(sessionStorage.length).toBe(1);
    expect(sessionStorage.getItem("unrelated")).toBe("1");
    expect(localStorage.getItem(SKIP_LISTENING_KEY)).toBeNull();
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
  });
});

describe("signOutAndClear", () => {
  it("signs out on the server, then clears the queue, the caches and the lesson results", async () => {
    const store = memoryStore();
    await store.add(attempt("i1"));
    const order: string[] = [];
    await signOutAndClear({
      store,
      logout: async () => void order.push("logout"),
      clearCaches: async () => void order.push("caches"),
      clearStorage: () => void order.push("storage"),
    });
    expect(order).toEqual(["logout", "caches", "storage"]);
    expect(await store.list()).toEqual([]);
  });

  it("deletes nothing when the server can't be reached", async () => {
    const store = memoryStore();
    await store.add(attempt("i1"));
    const clearCaches = vi.fn(async () => undefined);
    const clearStorage = vi.fn();
    await expect(
      signOutAndClear({
        store,
        logout: async () => {
          throw new TypeError("Failed to fetch");
        },
        clearCaches,
        clearStorage,
      }),
    ).rejects.toThrow("Failed to fetch");
    expect(await store.list()).toHaveLength(1);
    expect(clearCaches).not.toHaveBeenCalled();
    expect(clearStorage).not.toHaveBeenCalled();
  });
});

describe("logout", () => {
  it("posts /auth/logout with the CSRF header and never starts a guest session", async () => {
    document.cookie = "tamka_csrf=tok";
    const calls: Array<{ url: string; init: RequestInit }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        calls.push({ url, init });
        return new Response(null, { status: 204 });
      }),
    );
    await logout();
    expect(calls.map((c) => c.url)).toEqual(["/api/v1/auth/logout"]);
    expect((calls[0]!.init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("tok");
  });

  it("throws the API error on a refusal", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ error: { code: "csrf_failed", message: "no" } }), { status: 403 })));
    await expect(logout()).rejects.toBeInstanceOf(ApiError);
  });
});
