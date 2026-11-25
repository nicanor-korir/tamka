import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api/client";
import { flushQueue, isRejected, memoryStore, type QueuedEntry } from "@/lib/offline/queue";
import { LESSON_SYNCED_EVENT, sendEntry, syncNow, type LessonSyncedDetail } from "@/lib/offline/sync";

const attempt = (item: string, queuedAt = 1): QueuedEntry => ({
  kind: "attempt",
  queuedAt,
  body: {
    item_id: item,
    item_revision: 1,
    answer: { choice: 1 },
    latency_ms: 900,
    hints_used: 0,
    client_ts: "2026-11-23T08:00:00.000Z",
    idempotency_key: `00000000-0000-4000-8000-${item.padStart(12, "0")}`,
    context: "lesson",
  },
});
const completion: QueuedEntry = {
  kind: "complete",
  queuedAt: 2,
  body: { lesson_id: "sw.u01.l01", duration_ms: 60_000, lesson_session_id: "token" },
};
const offline = () => new TypeError("Failed to fetch");

describe("memoryStore", () => {
  it("lists entries oldest first and removes by id", async () => {
    const store = memoryStore();
    const a = await store.add(attempt("i1"));
    await store.add(attempt("i2"));
    await store.add(completion);
    expect((await store.list()).map((r) => r.entry.kind === "attempt" ? r.entry.body.item_id : "complete")).toEqual(["i1", "i2", "complete"]);
    await store.remove(a);
    expect((await store.list()).map((r) => r.id)).toEqual([2, 3]);
    await store.clear();
    expect(await store.list()).toEqual([]);
  });
});

describe("isRejected", () => {
  it("drops 4xx, retries 408/429, 5xx and network errors", () => {
    expect(isRejected(new ApiError(400, "invalid_lesson_session", ""))).toBe(true);
    expect(isRejected(new ApiError(404, "item_not_found", ""))).toBe(true);
    expect(isRejected(new ApiError(409, "revision_conflict", ""))).toBe(true);
    expect(isRejected(new ApiError(429, "rate_limited", ""))).toBe(false);
    expect(isRejected(new ApiError(408, "timeout", ""))).toBe(false);
    expect(isRejected(new ApiError(503, "unavailable", ""))).toBe(false);
    expect(isRejected(offline())).toBe(false);
  });
});

describe("flushQueue", () => {
  it("sends every entry in order and empties the queue", async () => {
    const store = memoryStore();
    for (const e of [attempt("i1"), attempt("i2"), completion]) await store.add(e);
    const sent: QueuedEntry[] = [];
    const result = await flushQueue(store, async (e) => void sent.push(e));
    expect(result).toEqual({ sent: 3, dropped: 0, remaining: 0 });
    expect(sent.map((e) => e.kind)).toEqual(["attempt", "attempt", "complete"]);
    expect(await store.list()).toEqual([]);
  });

  it("stops at a network error and keeps that entry and everything after it", async () => {
    const store = memoryStore();
    for (const e of [attempt("i1"), attempt("i2"), completion]) await store.add(e);
    let calls = 0;
    const result = await flushQueue(store, async () => {
      if (++calls === 2) throw offline();
    });
    expect(result).toEqual({ sent: 1, dropped: 0, remaining: 2 });
    expect((await store.list()).map((r) => r.entry.kind)).toEqual(["attempt", "complete"]);
  });

  it("sends an entry with the same idempotency key on every try until it's accepted", async () => {
    const store = memoryStore();
    await store.add(attempt("i1"));
    const keys: unknown[] = [];
    let calls = 0;
    const send = async (e: QueuedEntry) => {
      keys.push(e.kind === "attempt" ? e.body.idempotency_key : null);
      // The server stored the answer but the response never arrived (twice), then it got through.
      if (++calls < 3) throw calls === 1 ? offline() : new ApiError(504, "http_error", "Gateway Timeout");
    };
    expect(await flushQueue(store, send)).toMatchObject({ sent: 0, remaining: 1 });
    expect(await flushQueue(store, send)).toMatchObject({ sent: 0, remaining: 1 });
    expect(await flushQueue(store, send)).toEqual({ sent: 1, dropped: 0, remaining: 0 });
    expect(keys).toEqual(Array(3).fill("00000000-0000-4000-8000-0000000000i1"));
  });

  it("keeps entries on a 5xx for the next try", async () => {
    const store = memoryStore();
    await store.add(attempt("i1"));
    const result = await flushQueue(store, async () => {
      throw new ApiError(502, "http_error", "Bad Gateway");
    });
    expect(result).toEqual({ sent: 0, dropped: 0, remaining: 1 });
    expect(await store.list()).toHaveLength(1);
  });

  it("drops an entry the server rejects (4xx), reports it once, and carries on", async () => {
    const store = memoryStore();
    for (const e of [attempt("i1"), attempt("gone"), completion]) await store.add(e);
    const dropped = vi.fn();
    const result = await flushQueue(
      store,
      async (e) => {
        if (e.kind === "attempt" && e.body.item_id === "gone") throw new ApiError(404, "item_not_found", "No such item");
      },
      { onDropped: dropped },
    );
    expect(result).toEqual({ sent: 2, dropped: 1, remaining: 0 });
    expect(dropped).toHaveBeenCalledTimes(1);
    expect(await store.list()).toEqual([]);
  });
});

describe("syncNow", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    document.cookie = "tamka_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  });

  it("replays the raw bodies (no verdict) to the API, then announces the server's completion numbers", async () => {
    document.cookie = "tamka_csrf=tok";
    const posts: Array<{ url: string; body: Record<string, unknown> }> = [];
    const done = { xp: 12, accuracy: 1, duration_ms: 60_000, new_words: [], streak: null };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        posts.push({ url, body: JSON.parse(String(init.body)) as Record<string, unknown> });
        const body = url.endsWith("/complete") ? done : { verdict: "correct" };
        return new Response(JSON.stringify(body), { status: 200 });
      }),
    );
    const announced: LessonSyncedDetail[] = [];
    const listener = (e: Event) => announced.push((e as CustomEvent<LessonSyncedDetail>).detail);
    window.addEventListener(LESSON_SYNCED_EVENT, listener);

    const store = memoryStore();
    await store.add(attempt("i1"));
    await store.add(completion);
    expect(await syncNow(store)).toEqual({ sent: 2, dropped: 0, remaining: 0 });
    window.removeEventListener(LESSON_SYNCED_EVENT, listener);

    expect(posts.map((p) => p.url)).toEqual(["/api/v1/attempts", "/api/v1/lessons/sw.u01.l01/complete"]);
    expect(posts[0]!.body).toEqual({
      item_id: "i1",
      item_revision: 1,
      answer: { choice: 1 },
      latency_ms: 900,
      hints_used: 0,
      client_ts: "2026-11-23T08:00:00.000Z",
      idempotency_key: "00000000-0000-4000-8000-0000000000i1",
      client: "offline_sync",
      context: "lesson",
    });
    expect(posts[1]!.body).toEqual({ duration_ms: 60_000, lesson_session_id: "token", client: "offline_sync" });
    expect(announced).toEqual([{ lessonId: "sw.u01.l01", result: done }]);
  });

  it("runs one flush at a time", async () => {
    document.cookie = "tamka_csrf=tok";
    let calls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        calls++;
        return new Response("{}", { status: 200 });
      }),
    );
    const store = memoryStore();
    await store.add(attempt("i1"));
    const [a, b] = await Promise.all([syncNow(store), syncNow(store)]);
    expect(a).toBe(b);
    expect(calls).toBe(1);
  });

  it("announces a rejected completion with no result", async () => {
    document.cookie = "tamka_csrf=tok";
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ error: { code: "invalid_lesson_session", message: "expired" } }), { status: 400 })),
    );
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const announced: LessonSyncedDetail[] = [];
    const listener = (e: Event) => announced.push((e as CustomEvent<LessonSyncedDetail>).detail);
    window.addEventListener(LESSON_SYNCED_EVENT, listener);
    const store = memoryStore();
    await store.add(completion);
    expect(await syncNow(store)).toEqual({ sent: 0, dropped: 1, remaining: 0 });
    window.removeEventListener(LESSON_SYNCED_EVENT, listener);
    expect(announced).toEqual([{ lessonId: "sw.u01.l01", result: null }]);
    expect(warn).toHaveBeenCalledTimes(1);
    warn.mockRestore();
  });

  it("sendEntry posts review attempts with their context", async () => {
    document.cookie = "tamka_csrf=tok";
    const bodies: unknown[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init: RequestInit) => {
        bodies.push(JSON.parse(String(init.body)));
        return new Response("{}", { status: 200 });
      }),
    );
    const entry = attempt("i1");
    if (entry.kind === "attempt") entry.body.context = "review";
    await sendEntry(entry);
    // M7-03: the server counts queued answers as offline_sync in the product analytics.
    expect(bodies[0]).toMatchObject({ item_id: "i1", context: "review", client: "offline_sync" });
  });
});
