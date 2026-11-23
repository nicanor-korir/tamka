/**
 * "Available offline" (M7-02): after a lesson loads online, fetch its offline payload (the answer
 * key for provisional grading) and ask the service worker (public/sw.js) to cache it with the
 * lesson page, the page's scripts and styles, and the item audio.
 */
import { API_BASE } from "@/lib/api/client";
import { SW_ENABLED } from "./flags";
import { answerKeysOf, type AnswerKeys } from "./provisional";

export const offlineLessonUrl = (lessonId: string): string => `${API_BASE}/lessons/${encodeURIComponent(lessonId)}?offline=1`;

/** GET /lessons/{id}?offline=1 as text (to hand to the worker as is) plus the parsed answer keys. */
export async function fetchOfflineLesson(lessonId: string): Promise<{ body: string; keys: AnswerKeys } | null> {
  try {
    const res = await fetch(offlineLessonUrl(lessonId), { credentials: "same-origin", headers: { Accept: "application/json" } });
    if (!res.ok) return null;
    const body = await res.text();
    return { body, keys: answerKeysOf(JSON.parse(body)) };
  } catch {
    // Offline already (the worker had nothing cached), or a bad body: no provisional grading.
    return null;
  }
}

/** Same-origin build assets this page has loaded (scripts, styles, fonts), so a reload works offline. */
function loadedAssets(): string[] {
  const urls = new Set<string>();
  const add = (href: string | null | undefined) => {
    if (!href) return;
    try {
      const url = new URL(href, location.href);
      if (url.origin === location.origin && url.pathname.startsWith("/_next/static/")) urls.add(url.href);
    } catch {
      // not a URL
    }
  };
  for (const entry of performance.getEntriesByType?.("resource") ?? []) add(entry.name);
  for (const script of Array.from(document.scripts)) add(script.src);
  for (const link of Array.from(document.querySelectorAll<HTMLLinkElement>("link[href]"))) add(link.href);
  return [...urls];
}

/**
 * Asks the active service worker to cache the lesson. Resolves true once the page, its assets and
 * the answer key are cached (audio is best effort), false without a worker or on failure.
 */
export async function cacheLessonOffline(lessonId: string, body: string, audio: string[], timeoutMs = 30_000): Promise<boolean> {
  if (!SW_ENABLED || typeof navigator === "undefined" || !("serviceWorker" in navigator)) return false;
  const registration = await Promise.race([navigator.serviceWorker.ready, new Promise<null>((r) => setTimeout(() => r(null), timeoutMs))]);
  const worker = registration?.active;
  if (!worker) return false;
  return new Promise<boolean>((resolve) => {
    const channel = new MessageChannel();
    const timer = setTimeout(() => resolve(false), timeoutMs);
    channel.port1.onmessage = (event: MessageEvent<{ ok?: boolean }>) => {
      clearTimeout(timer);
      resolve(event.data?.ok === true);
    };
    worker.postMessage(
      {
        type: "cache-lesson",
        page: `/lesson/${encodeURIComponent(lessonId)}`,
        api: { url: offlineLessonUrl(lessonId), body },
        assets: loadedAssets(),
        audio,
      },
      [channel.port2],
    );
  });
}
