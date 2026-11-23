/**
 * Whether this build registers the service worker (M7-02): production builds always; `next dev`
 * only with NEXT_PUBLIC_ENABLE_SW=1 (the e2e web server sets it). Plain dev stays worker-free so a
 * cache-first script never hides an edit. Kept in its own module: the root layout imports it.
 */
export const SW_ENABLED = process.env.NODE_ENV === "production" || process.env.NEXT_PUBLIC_ENABLE_SW === "1";

/** Fired on window when a queued lesson completion has synced (lib/offline/sync.ts). */
export const LESSON_SYNCED_EVENT = "tamka:lesson-synced";
