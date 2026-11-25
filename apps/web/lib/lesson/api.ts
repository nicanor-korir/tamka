/** Lesson endpoints (docs/05-API.md → Courses and lessons, Attempts). Transport: lib/api/client.ts. */
import { postJson } from "@/lib/api/client";
import type { AttemptContext } from "./source";
import type { Answer, AttemptResult, CompleteResult } from "./types";

export { API_BASE, APP_VERSION_HEADER, ApiError, ensureSession, readCookie, startGuestSession } from "@/lib/api/client";

export interface AttemptIn {
  item_id: string;
  item_revision: number;
  answer: Answer;
  latency_ms: number;
  hints_used: number;
  client_ts: string;
  /**
   * One UUID per answer, the same on every retry of it (the offline queue stores it in the body):
   * the server logs the answer once and replays its verdict to a retry (docs/05-API.md → Attempts).
   * Optional on the wire; the player always sends one.
   */
  idempotency_key?: string;
  /** M7-03 analytics: "offline_sync" when the offline queue sends an answer given earlier. */
  client?: SendClient;
}

/** Who sends an answer or a completion, for the product analytics only (M7-03). */
export type SendClient = "web" | "offline_sync";

/**
 * A random (v4) UUID. `crypto.randomUUID` exists only in secure contexts (HTTPS, localhost); on
 * plain HTTP (a dev server opened by LAN address) there's no key and the server logs every send.
 * Kept this small on purpose: the lesson route is at its JS budget.
 */
export const newIdempotencyKey = (): string | undefined => globalThis.crypto?.randomUUID?.();

/** `context: "review"` for review sessions (M4-02): the server updates the card as a review. */
export const postAttempt = (attempt: AttemptIn, context: AttemptContext = "lesson"): Promise<AttemptResult> =>
  postJson<AttemptResult>("/attempts", { ...attempt, context });

/** `lesson_session_id` comes from GET /lessons/{id}; the server's clock bounds the run. */
export const completeLesson = (lessonId: string, body: { duration_ms: number; lesson_session_id: string; client?: SendClient }): Promise<CompleteResult> =>
  postJson<CompleteResult>(`/lessons/${encodeURIComponent(lessonId)}/complete`, body);
