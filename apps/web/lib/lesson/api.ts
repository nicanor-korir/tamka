/**
 * Browser-side calls to the API through the same-origin proxy (`/api/*` → API_ORIGIN, see
 * next.config.ts), so the session and CSRF cookies just work. Contract: docs/05-API.md.
 */
import type { Answer, AttemptResult, CompleteResult } from "./types";

export const API_BASE = "/api/v1";
const CSRF_COOKIE = "tamka_csrf";
export const APP_VERSION_HEADER = `web-${process.env.NEXT_PUBLIC_APP_VERSION ?? "0.0.0"}`.slice(0, 32);

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function readCookie(name: string, cookie: string = typeof document === "undefined" ? "" : document.cookie): string | null {
  for (const part of cookie.split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === name) return decodeURIComponent(v.join("="));
  }
  return null;
}

async function asApiError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as { error?: { code?: string; message?: string } };
    return new ApiError(res.status, body.error?.code ?? "http_error", body.error?.message ?? res.statusText);
  } catch {
    return new ApiError(res.status, "http_error", res.statusText || `HTTP ${res.status}`);
  }
}

/** Starts a guest session (idempotent for guests). Sets `tamka_session` and `tamka_csrf`. */
export async function startGuestSession(): Promise<void> {
  const res = await fetch(`${API_BASE}/session/guest`, { method: "POST", credentials: "same-origin" });
  // 409 already_signed_in: a user session exists, which is fine.
  if (!res.ok && res.status !== 409) throw await asApiError(res);
}

/** Makes sure there's a session and a CSRF cookie before the first mutating request. */
export async function ensureSession(): Promise<void> {
  if (!readCookie(CSRF_COOKIE)) await startGuestSession();
}

/** POST with the CSRF header; on a missing/expired session it starts one and retries once. */
async function postJson<T>(path: string, body: unknown): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    await ensureSession();
    const res = await fetch(`${API_BASE}${path}`, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": readCookie(CSRF_COOKIE) ?? "",
        "X-App-Version": APP_VERSION_HEADER,
      },
      body: JSON.stringify(body),
    });
    if (res.ok) return (await res.json()) as T;
    const error = await asApiError(res);
    if (attempt === 0 && (error.code === "auth_required" || error.code === "csrf_failed")) {
      await startGuestSession();
      continue;
    }
    throw error;
  }
}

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
