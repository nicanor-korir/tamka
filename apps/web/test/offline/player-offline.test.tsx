/**
 * M7-02: the lesson player when POST /attempts can't reach the server. It grades provisionally
 * against the cached answer key, says so, queues the raw attempt, and syncs when back online:
 * the server re-grades and its numbers are the ones shown (CLAUDE.md rule 8).
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LessonPlayer, OFFLINE_DONE_COPY, OFFLINE_NOTE, SYNCED_COPY } from "@/app/lesson/[id]/LessonPlayer";
import { lessonSource } from "@/lib/lesson/source";
import type { ItemDTO } from "@/lib/lesson/types";
import { memoryStore, type QueueStore } from "@/lib/offline/queue";
import { syncNow } from "@/lib/offline/sync";
import { chooseMeaning, chooseTarget, lesson, result } from "../lesson/fixtures";

const router = { push: vi.fn(), replace: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

// jsdom has no IndexedDB: the player's queue is the in-memory store with the same contract.
const mem = vi.hoisted(() => ({ store: null as QueueStore | null }));
vi.mock("@/lib/offline/queue", async (importOriginal) => {
  const mod = await importOriginal<typeof import("@/lib/offline/queue")>();
  return { ...mod, defaultStore: () => mem.store! };
});

class FakeAudio {
  src = "";
  play() {
    return Promise.resolve();
  }
  pause() {}
}

const ITEMS: ItemDTO[] = [chooseMeaning, chooseTarget];
/** GET /lessons/{id}?offline=1: the same items plus their answer keys (indexes as shown). */
const offlinePayload = {
  ...lesson(ITEMS),
  items: [
    { ...chooseMeaning, answer_key: { correct: 1, accepted: null, strict: null } },
    { ...chooseTarget, answer_key: { correct: 1, accepted: null, strict: null } },
  ],
};

let online = true;
let attemptStatus = 200;
let offlineKeyServed = false;
const posted: Array<{ url: string; body: Record<string, unknown> }> = [];

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  online = true;
  attemptStatus = 200;
  offlineKeyServed = false;
  posted.length = 0;
  router.replace.mockReset();
  mem.store = memoryStore();
  vi.stubGlobal("Audio", FakeAudio);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      if (url.endsWith("?offline=1")) {
        offlineKeyServed = true;
        return new Response(JSON.stringify(offlinePayload), { status: 200 });
      }
      if (!online) throw new TypeError("Failed to fetch");
      const body = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
      posted.push({ url, body });
      if (url === "/api/v1/attempts") {
        if (attemptStatus !== 200) return new Response(JSON.stringify({ error: { code: "http_error", message: "boom" } }), { status: attemptStatus });
        return new Response(JSON.stringify(result({ verdict: "correct" })), { status: 200 });
      }
      if (url.endsWith("/complete")) {
        return new Response(JSON.stringify({ xp: 13, accuracy: 0.5, duration_ms: 1000, new_words: [], streak: null }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  sessionStorage.clear();
  document.cookie = "tamka_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

const key = (k: string) => act(() => void fireEvent.keyDown(window, { key: k }));
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const status = () => screen.getByRole("status");

/** Renders the lesson and waits until the background fetch has the answer key. */
async function playOfflineReady() {
  render(<LessonPlayer source={lessonSource(lesson(ITEMS))} />);
  await waitFor(() => expect(offlineKeyServed).toBe(true));
  // Let the response body parse into the ref.
  await act(async () => {
    await new Promise((r) => setTimeout(r, 10));
  });
}

describe("LessonPlayer offline (M7-02)", () => {
  it("grades provisionally, queues raw attempts, ends pending, then syncs and shows the server's result", async () => {
    await playOfflineReady();
    online = false;

    key("2"); // "Thank you": right
    key("Enter");
    await waitFor(() => expect(status().textContent).toContain(OFFLINE_NOTE));
    expect(status().textContent).toContain("Wega mũno!");
    const queued = await mem.store!.list();
    expect(queued).toHaveLength(1);
    const first = queued[0]!.entry;
    expect(first.kind).toBe("attempt");
    // The raw answer only: the provisional verdict is never stored or sent.
    expect(Object.keys(first.body).sort()).toEqual(["answer", "client_ts", "context", "hints_used", "idempotency_key", "item_id", "item_revision", "latency_ms"]);
    expect(first.body).toMatchObject({ item_id: chooseMeaning.id, answer: { choice: 1 }, context: "lesson" });
    const firstKey = first.kind === "attempt" ? first.body.idempotency_key : undefined;
    expect(firstKey).toMatch(UUID);

    key("Enter"); // continue
    key("1"); // "Nĩ wega": wrong
    key("Enter");
    await waitFor(() => expect(status().textContent).toContain("Not quite"));
    expect(status().textContent).toContain("Correct answer: Wĩ mwega?.");
    expect(status().textContent).toContain(OFFLINE_NOTE);

    key("Enter");
    key("2"); // the re-queued item, right this time
    key("Enter");
    await waitFor(() => expect(status().textContent).toContain(OFFLINE_NOTE));
    key("Enter");

    await waitFor(() => expect(screen.getByText(OFFLINE_DONE_COPY)).toBeTruthy());
    expect(screen.queryByText(/XP|%/)).toBeNull();
    expect((await mem.store!.list()).map((r) => r.entry.kind)).toEqual(["attempt", "attempt", "attempt", "complete"]);
    expect(posted).toEqual([]);
    expect(router.replace).not.toHaveBeenCalled();

    online = true;
    await act(async () => {
      window.dispatchEvent(new Event("online"));
    });
    await waitFor(() => expect(screen.getByText(SYNCED_COPY)).toBeTruthy());
    expect(posted.map((p) => p.url)).toEqual(["/api/v1/attempts", "/api/v1/attempts", "/api/v1/attempts", "/api/v1/lessons/ki.u01.l01/complete"]);
    expect(posted.map((p) => p.body.item_id).slice(0, 3)).toEqual([chooseMeaning.id, chooseTarget.id, chooseTarget.id]);
    expect(posted[3]!.body).toMatchObject({ lesson_session_id: "session-token-ki" });
    // Each answer went with the key it was queued with; three answers, three different keys.
    const keys = posted.slice(0, 3).map((p) => p.body.idempotency_key);
    expect(keys[0]).toBe(firstKey);
    expect(new Set(keys).size).toBe(3);
    expect(await mem.store!.list()).toEqual([]);
    // The done page reads the server's numbers.
    expect(JSON.parse(sessionStorage.getItem("tamka.lessonResult.ki.u01.l01") ?? "{}").result.xp).toBe(13);
    expect(screen.getByRole("link", { name: "See your results" }).getAttribute("href")).toBe("/lesson/ki.u01.l01/done");
  });

  it("sends the same idempotency key when a sync is retried", async () => {
    await playOfflineReady();
    online = false;
    key("2");
    key("Enter");
    await waitFor(() => expect(status().textContent).toContain(OFFLINE_NOTE));
    const entry = (await mem.store!.list())[0]!.entry;
    const queuedKey = entry.kind === "attempt" ? entry.body.idempotency_key : undefined;
    expect(queuedKey).toMatch(UUID);

    // The first sync reaches the server, which stores the answer, but the response is lost (502 from
    // a proxy): the entry stays queued. The retry carries the same key, so the server replays it.
    online = true;
    attemptStatus = 502;
    expect(await syncNow(mem.store!)).toMatchObject({ sent: 0, remaining: 1 });
    attemptStatus = 200;
    expect(await syncNow(mem.store!)).toMatchObject({ sent: 1, remaining: 0 });
    expect(posted.map((p) => p.body.idempotency_key)).toEqual([queuedKey, queuedKey]);
  });

  it("keeps the key when the same answer is checked again after an error, and not otherwise", async () => {
    await playOfflineReady();
    attemptStatus = 503;
    key("2");
    key("Enter");
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("We couldn't reach Tamka"));
    attemptStatus = 200;
    key("Enter"); // check the same answer again
    await waitFor(() => expect(posted).toHaveLength(2));
    expect(posted[1]!.body.idempotency_key).toBe(posted[0]!.body.idempotency_key);
    key("Enter"); // continue
    key("2");
    key("Enter");
    await waitFor(() => expect(posted).toHaveLength(3));
    expect(posted[2]!.body.idempotency_key).not.toBe(posted[0]!.body.idempotency_key);
  });

  it("treats an HTTP error as an error, not as offline", async () => {
    await playOfflineReady();
    attemptStatus = 503;
    key("2");
    key("Enter");
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("We couldn't reach Tamka"));
    expect(await mem.store!.list()).toEqual([]);
  });

  it("sends a new answer straight away once the queue has flushed", async () => {
    await playOfflineReady();
    online = false;
    key("2");
    key("Enter");
    await waitFor(() => expect(status().textContent).toContain(OFFLINE_NOTE));
    key("Enter");

    online = true;
    key("2");
    key("Enter");
    await waitFor(() => expect(posted).toHaveLength(2));
    // The queued answer first, then the new one, which is graded by the server: no offline note.
    expect(posted.map((p) => p.body.item_id)).toEqual([chooseMeaning.id, chooseTarget.id]);
    await waitFor(() => expect(status().textContent).not.toContain(OFFLINE_NOTE));
  });
});
