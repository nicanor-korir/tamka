/** Lesson endpoints (docs/05-API.md → Courses and lessons, Attempts). Transport: lib/api/client.ts. */
import { postJson } from "@/lib/api/client";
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

export const postAttempt = (attempt: AttemptIn): Promise<AttemptResult> =>
  postJson<AttemptResult>("/attempts", { ...attempt, context: "lesson" });

/** `lesson_session_id` comes from GET /lessons/{id}; the server's clock bounds the run. */
export const completeLesson = (lessonId: string, body: { duration_ms: number; lesson_session_id: string }): Promise<CompleteResult> =>
  postJson<CompleteResult>(`/lessons/${encodeURIComponent(lessonId)}/complete`, body);
