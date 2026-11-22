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
}

/** `context: "review"` for review sessions (M4-02): the server updates the card as a review. */
export const postAttempt = (attempt: AttemptIn, context: AttemptContext = "lesson"): Promise<AttemptResult> =>
  postJson<AttemptResult>("/attempts", { ...attempt, context });

/** `lesson_session_id` comes from GET /lessons/{id}; the server's clock bounds the run. */
export const completeLesson = (lessonId: string, body: { duration_ms: number; lesson_session_id: string }): Promise<CompleteResult> =>
  postJson<CompleteResult>(`/lessons/${encodeURIComponent(lessonId)}/complete`, body);
