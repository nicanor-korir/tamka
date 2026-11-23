/**
 * The offline queue (M7-02): attempts and lesson completions that couldn't reach the API, kept on
 * the device in order until they sync (docs/05-API.md → Offline lessons; docs/09 → on the device).
 *
 * Entries hold the raw request bodies only, exactly what postAttempt / completeLesson would have
 * sent. Never a verdict: the server re-grades every attempt when it syncs (CLAUDE.md rule 8).
 *
 * Storage sits behind QueueStore so the flush logic is tested with the in-memory store; the
 * browser uses raw IndexedDB (no dependency).
 */
import type { AttemptContext } from "@/lib/lesson/source";
import type { Answer } from "@/lib/lesson/types";

/** The POST /attempts body. */
export interface AttemptBody {
  item_id: string;
  item_revision: number;
  answer: Answer;
  latency_ms: number;
  hints_used: number;
  client_ts: string;
  /** Generated when the learner checked the answer; every retry sends the same one. Entries queued
   * before keys existed have none (the server then logs each send). */
  idempotency_key?: string;
  context: AttemptContext;
}

/** The POST /lessons/{id}/complete body, plus the lesson it completes. */
export interface CompletionBody {
  lesson_id: string;
  duration_ms: number;
  lesson_session_id: string;
}

export type QueuedEntry =
  | { kind: "attempt"; body: AttemptBody; queuedAt: number }
  | { kind: "complete"; body: CompletionBody; queuedAt: number };

export interface Stored {
  id: number;
  entry: QueuedEntry;
}

export interface QueueStore {
  add(entry: QueuedEntry): Promise<number>;
  /** Oldest first. */
  list(): Promise<Stored[]>;
  remove(id: number): Promise<void>;
  /** Deletes every entry (signing out on a shared device). */
  clear(): Promise<void>;
}

/** For tests (and as a fallback shape): same contract as the IndexedDB store. */
export function memoryStore(): QueueStore {
  let next = 1;
  const rows = new Map<number, QueuedEntry>();
  return {
    add: async (entry) => {
      const id = next++;
      rows.set(id, structuredClone(entry));
      return id;
    },
    list: async () => [...rows.entries()].sort(([a], [b]) => a - b).map(([id, entry]) => ({ id, entry: structuredClone(entry) })),
    remove: async (id) => {
      rows.delete(id);
    },
    clear: async () => {
      rows.clear();
    },
  };
}

const DB_NAME = "tamka-offline";
const STORE = "queue";

function request<T>(req: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error ?? new Error("IndexedDB request failed"));
  });
}

let opening: Promise<IDBDatabase> | null = null;

function openDb(): Promise<IDBDatabase> {
  opening ??= new Promise<IDBDatabase>((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => {
      // Auto-increment keys keep insertion order, which is the order the flush replays.
      req.result.createObjectStore(STORE, { keyPath: "id", autoIncrement: true });
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error ?? new Error("IndexedDB unavailable"));
  }).catch((e: unknown) => {
    opening = null;
    throw e;
  });
  return opening;
}

async function withStore<T>(mode: IDBTransactionMode, run: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await openDb();
  return request(run(db.transaction(STORE, mode).objectStore(STORE)));
}

/** The browser store: one IndexedDB object store, `tamka-offline` → `queue`. */
export function idbStore(): QueueStore {
  return {
    add: async (entry) => Number(await withStore("readwrite", (s) => s.add({ ...entry }))),
    list: async () => {
      const rows = await withStore<Array<QueuedEntry & { id: number }>>("readonly", (s) => s.getAll());
      return rows.map(({ id, ...entry }) => ({ id, entry: entry as QueuedEntry }));
    },
    remove: async (id) => {
      await withStore("readwrite", (s) => s.delete(id));
    },
    clear: async () => {
      await withStore("readwrite", (s) => s.clear());
    },
  };
}

let browserStore: QueueStore | null = null;

/** The device's queue (IndexedDB). */
export const defaultStore = (): QueueStore => (browserStore ??= idbStore());

// ───────────── flushing ─────────────

/** What sending an entry may throw: an HTTP error carries its status; anything else is the network. */
export interface HttpFailure {
  status: number;
  code?: string;
}

const httpStatus = (e: unknown): number | null =>
  typeof e === "object" && e !== null && "status" in e && typeof (e as HttpFailure).status === "number" ? (e as HttpFailure).status : null;

/** 4xx means the server looked at it and said no: retrying won't help. Except "slow down" (408, 429). */
export const isRejected = (e: unknown): boolean => {
  const status = httpStatus(e);
  return status !== null && status >= 400 && status < 500 && status !== 408 && status !== 429;
};

export interface FlushResult {
  sent: number;
  dropped: number;
  remaining: number;
}

export interface FlushHooks {
  /** Called with each entry the server accepted and its response. */
  onSent?: (entry: QueuedEntry, response: unknown) => void;
  /** Called once per entry the server rejected (4xx); the entry is dropped. */
  onDropped?: (entry: QueuedEntry, error: unknown) => void;
}

/**
 * Sends every queued entry in order. Accepted → removed. Rejected (4xx) → removed and reported once.
 * Network error or 5xx → stop here and keep it and everything after it for the next try, so the
 * server sees answers in the order they were given and the completion after its attempts.
 */
export async function flushQueue(store: QueueStore, send: (entry: QueuedEntry) => Promise<unknown>, hooks: FlushHooks = {}): Promise<FlushResult> {
  const rows = await store.list();
  let sent = 0;
  let dropped = 0;
  for (const [i, { id, entry }] of rows.entries()) {
    try {
      const response = await send(entry);
      await store.remove(id);
      sent++;
      hooks.onSent?.(entry, response);
    } catch (e) {
      if (!isRejected(e)) return { sent, dropped, remaining: rows.length - i };
      await store.remove(id);
      dropped++;
      hooks.onDropped?.(entry, e);
    }
  }
  return { sent, dropped, remaining: 0 };
}
