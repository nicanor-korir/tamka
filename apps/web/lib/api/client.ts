/**
 * Browser-side calls to the API through the same-origin proxy (`/api/*` → API_ORIGIN, see
 * next.config.ts), so the session and CSRF cookies are first-party. Contract: docs/05-API.md.
 * Server Components use lib/api-server.ts instead.
 */

export const API_BASE = "/api/v1";
export const CSRF_COOKIE = "tamka_csrf";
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

export async function asApiError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as { error?: { code?: string; message?: string } };
    return new ApiError(res.status, body.error?.code ?? "http_error", body.error?.message ?? res.statusText);
  } catch {
    return new ApiError(res.status, "http_error", res.statusText || `HTTP ${res.status}`);
  }
}

/** 204 No Content has no body; everything else is JSON. */
async function body<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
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

/** GET as the current browser session (or none). */
export async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { credentials: "same-origin", headers: { Accept: "application/json" } });
  if (!res.ok) throw await asApiError(res);
  return body<T>(res);
}

/** POST with the CSRF header; on a missing/expired session it starts a guest one and retries once. */
export async function postJson<T>(path: string, payload: unknown): Promise<T> {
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
      body: JSON.stringify(payload),
    });
    if (res.ok) return body<T>(res);
    const error = await asApiError(res);
    if (attempt === 0 && (error.code === "auth_required" || error.code === "csrf_failed")) {
      await startGuestSession();
      continue;
    }
    throw error;
  }
}

/**
 * A signed-in request with the CSRF header and any body (no guest fallback): reviewer DELETEs and
 * raw uploads such as a recording (M7-08), where `contentType` is the body's type.
 */
export async function sendWithCsrf<T>(method: "POST" | "DELETE", path: string, payload?: Blob, contentType?: string): Promise<T> {
  const headers: Record<string, string> = { "X-CSRF-Token": readCookie(CSRF_COOKIE) ?? "", "X-App-Version": APP_VERSION_HEADER };
  if (contentType) headers["Content-Type"] = contentType;
  const res = await fetch(`${API_BASE}${path}`, { method, credentials: "same-origin", headers, body: payload });
  if (!res.ok) throw await asApiError(res);
  return body<T>(res);
}

/** POST without a session or CSRF header (only `/auth/verify`: the one-time token is the credential). */
export async function postPublic<T>(path: string, payload: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-App-Version": APP_VERSION_HEADER },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw await asApiError(res);
  return body<T>(res);
}
