/** Server-side API access for Server Components (docs/03 → Data). Browser code uses lib/lesson/api.ts. */

/** Where the API listens, as seen from the Next server. Same value the /api rewrite uses. */
export const apiOrigin = (): string => (process.env.API_ORIGIN ?? "http://127.0.0.1:8000").replace(/\/$/, "");

export async function apiGet<T>(path: string): Promise<{ ok: true; data: T } | { ok: false; status: number }> {
  try {
    // Lessons carry signed audio URLs (1 h), so never cache them in the data cache.
    const res = await fetch(`${apiOrigin()}${path}`, { cache: "no-store", headers: { Accept: "application/json" } });
    if (!res.ok) return { ok: false, status: res.status };
    return { ok: true, data: (await res.json()) as T };
  } catch {
    return { ok: false, status: 503 };
  }
}
