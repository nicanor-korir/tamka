/* Tamka service worker (M7-02: the current lesson works offline). Plain JS, no build step.
 *
 * Strategies (docs/05-API.md → Offline lessons):
 *   /_next/static/*                 cache-first (content-hashed in production builds)
 *   navigations to /lesson/*        network-first, falling back to the cached page
 *   GET /api/v1/lessons/*           network-first, falling back to the cached response
 *   audio (signed URLs)             cache-first, keyed WITHOUT the query string (the signature changes)
 *   everything else                 passthrough (POSTs are never touched: attempts that fail offline
 *                                   are queued by the page in IndexedDB, not here)
 *
 * The player posts {type: "cache-lesson", ...} after a lesson loads online, so the page, its
 * scripts, its offline answer key and its audio are cached before the learner loses the network.
 * Bump VERSION when a strategy or cache layout changes: activate deletes every older tamka-* cache.
 */
const VERSION = "v1";
const CACHES = {
  static: `tamka-static-${VERSION}`,
  pages: `tamka-pages-${VERSION}`,
  api: `tamka-api-${VERSION}`,
  audio: `tamka-audio-${VERSION}`,
};
/** Oldest entries go first beyond these (Cache Storage keeps insertion order). */
const LIMITS = { pages: 20, api: 20, audio: 200 };
const AUDIO_EXT = /\.(opus|ogg|oga|mp3|m4a|aac|wav|webm)$/i;

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const keep = new Set(Object.values(CACHES));
      for (const name of await caches.keys()) {
        if (name.startsWith("tamka-") && !keep.has(name)) await caches.delete(name);
      }
      await self.clients.claim();
    })(),
  );
});

const sameOrigin = (url) => url.origin === self.location.origin;
const isAudio = (request, url) => request.destination === "audio" || AUDIO_EXT.test(url.pathname);
/** Signed audio URLs change their query on every lesson load; the clip itself doesn't. */
const audioKey = (url) => `${url.origin}${url.pathname}`;

async function trim(name, limit) {
  const cache = await caches.open(name);
  const keys = await cache.keys();
  for (const key of keys.slice(0, Math.max(0, keys.length - limit))) await cache.delete(key);
}

async function put(name, key, response, limit) {
  const cache = await caches.open(name);
  await cache.put(key, response);
  if (limit) await trim(name, limit);
}

async function cacheFirst(name, request, key = request) {
  const cached = await caches.match(key, { cacheName: name });
  if (cached) return cached;
  const response = await fetch(request);
  // Opaque (cross-origin no-cors) audio responses have status 0 but are still playable.
  if (response.ok || response.type === "opaque") await put(name, key, response.clone(), LIMITS[nameOf(name)]);
  return response;
}

async function networkFirst(name, request, key = request) {
  try {
    const response = await fetch(request);
    if (response.ok) await put(name, key, response.clone(), LIMITS[nameOf(name)]);
    return response;
  } catch (error) {
    const cached = await caches.match(key, { cacheName: name });
    if (cached) return cached;
    throw error;
  }
}

function nameOf(cacheName) {
  return Object.keys(CACHES).find((k) => CACHES[k] === cacheName);
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);

  if (sameOrigin(url) && url.pathname.startsWith("/_next/static/")) {
    event.respondWith(cacheFirst(CACHES.static, request));
  } else if (request.mode === "navigate" && sameOrigin(url) && url.pathname.startsWith("/lesson/")) {
    // Keyed by path: a lesson page is the same page whatever its query string.
    event.respondWith(networkFirst(CACHES.pages, request, url.pathname));
  } else if (sameOrigin(url) && url.pathname.startsWith("/api/v1/lessons/")) {
    event.respondWith(networkFirst(CACHES.api, request));
  } else if (isAudio(request, url) && !request.headers.has("range")) {
    event.respondWith(cacheFirst(CACHES.audio, request, audioKey(url)));
  } else if (isAudio(request, url)) {
    // Range requests: answer from the cache when we have the whole clip, else go to the network.
    event.respondWith(caches.match(audioKey(url), { cacheName: CACHES.audio }).then((cached) => cached ?? fetch(request)));
  }
  // Everything else: no respondWith, so the browser handles it as if there were no worker.
});

/** Audio may live on another origin without CORS: fall back to an opaque response, which <audio> can still play. */
async function fetchAudio(href) {
  try {
    return await fetch(href, { mode: "cors", credentials: "omit" });
  } catch {
    return fetch(href, { mode: "no-cors", credentials: "omit" });
  }
}

/**
 * {type: "cache-lesson", page, api: {url, body}, assets: [url], audio: [url]}. Replies on the
 * message port with {ok: true} when everything required (page, scripts, answer key) is cached;
 * audio is best effort.
 */
async function cacheLesson(data) {
  const origin = self.location.origin;
  const page = new URL(data.page, origin);
  if (!sameOrigin(page) || !page.pathname.startsWith("/lesson/")) throw new Error("not a lesson page");

  const pageResponse = await fetch(page.pathname, { credentials: "same-origin" });
  if (!pageResponse.ok) throw new Error(`page: HTTP ${pageResponse.status}`);
  await put(CACHES.pages, page.pathname, pageResponse, LIMITS.pages);

  if (data.api) {
    const api = new URL(data.api.url, origin);
    if (!sameOrigin(api) || !api.pathname.startsWith("/api/v1/lessons/")) throw new Error("not a lesson API URL");
    const body = new Response(data.api.body, { headers: { "Content-Type": "application/json" } });
    await put(CACHES.api, api.href, body, LIMITS.api);
  }

  const statics = await caches.open(CACHES.static);
  for (const href of data.assets ?? []) {
    const url = new URL(href, origin);
    if (!sameOrigin(url) || !url.pathname.startsWith("/_next/static/")) continue;
    if (await statics.match(url.href)) continue;
    const response = await fetch(url.href, { credentials: "same-origin" });
    if (response.ok) await statics.put(url.href, response);
  }

  for (const href of data.audio ?? []) {
    try {
      const url = new URL(href, origin);
      const key = audioKey(url);
      if (await caches.match(key, { cacheName: CACHES.audio })) continue;
      const response = await fetchAudio(url.href);
      if (response.ok || response.type === "opaque") await put(CACHES.audio, key, response, LIMITS.audio);
    } catch {
      // Best effort: the lesson still works offline without a clip (Play just fails).
    }
  }
}

self.addEventListener("message", (event) => {
  const data = event.data;
  if (!data || data.type !== "cache-lesson") return;
  const port = event.ports[0];
  event.waitUntil(
    cacheLesson(data).then(
      () => port?.postMessage({ ok: true }),
      (error) => port?.postMessage({ ok: false, error: String(error && error.message ? error.message : error) }),
    ),
  );
});
