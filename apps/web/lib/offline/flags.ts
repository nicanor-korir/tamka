/**
 * Whether this build registers the service worker (M7-02): production builds always; `next dev`
 * only with NEXT_PUBLIC_ENABLE_SW=1 (the e2e web server sets it). Plain dev stays worker-free so a
 * cache-first script never hides an edit. Kept in its own module: the root layout imports it.
 */
export const SW_ENABLED = process.env.NODE_ENV === "production" || process.env.NEXT_PUBLIC_ENABLE_SW === "1";

/** Fired on window when a queued lesson completion has synced (lib/offline/sync.ts). */
export const LESSON_SYNCED_EVENT = "tamka:lesson-synced";

/**
 * Inline <script> for the root layout (M7-02): registers public/sw.js after `load`, or, where the
 * worker is off (plain `next dev`), unregisters one left over from a production build. Inline, not a
 * client component, so it adds nothing to any route's bundled JavaScript.
 */
export const swBootScript = (enabled: boolean): string =>
  enabled
    ? `window.addEventListener("load",function(){var s=navigator.serviceWorker;if(s)s.register("/sw.js",{scope:"/"}).catch(function(){})});`
    : `(function(){var s=navigator.serviceWorker;if(s&&s.getRegistrations)s.getRegistrations().then(function(r){r.forEach(function(x){x.unregister()})},function(){})})();`;
