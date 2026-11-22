/** Server-side API access for Server Components (docs/03 → Data). Browser code uses lib/api/client.ts. */
import { cookies } from "next/headers";

/** Where the API listens, as seen from the Next server. Same value the /api rewrite uses. */
export const apiOrigin = (): string => (process.env.API_ORIGIN ?? "http://127.0.0.1:8000").replace(/\/$/, "");

export const SESSION_COOKIE = "tamka_session";

export interface ApiGetOptions {
  /** Forward the browser's cookies, so the API sees this learner's session (progress, /me). */
  session?: boolean;
  /** Cache public data for this many seconds (ISR). Default: never cache. */
  revalidate?: number;
}

export type ApiResult<T> = { ok: true; data: T } | { ok: false; status: number; code?: string };

/** True when the browser sent a session cookie (it may still be expired or invalid). */
export async function hasSessionCookie(): Promise<boolean> {
  return (await cookies()).has(SESSION_COOKIE);
}

export async function apiGet<T>(path: string, options: ApiGetOptions = {}): Promise<ApiResult<T>> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.session) {
    const cookie = (await cookies()).toString();
    if (cookie) headers.Cookie = cookie;
  }
  // Lessons carry signed audio URLs (1 h) and progress is per learner: no data cache unless asked.
  const cache: RequestInit = options.revalidate !== undefined && !options.session ? { next: { revalidate: options.revalidate } } : { cache: "no-store" };
  try {
    const res = await fetch(`${apiOrigin()}${path}`, { ...cache, headers });
    if (!res.ok) {
      let code: string | undefined;
      try {
        code = ((await res.json()) as { error?: { code?: string } }).error?.code;
      } catch {
        code = undefined;
      }
      return { ok: false, status: res.status, code };
    }
    return { ok: true, data: (await res.json()) as T };
  } catch {
    return { ok: false, status: 503 };
  }
}
