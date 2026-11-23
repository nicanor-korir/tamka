"use client";

import { useEffect } from "react";
import { SW_ENABLED } from "@/lib/offline/flags";

/**
 * Registers the service worker (public/sw.js) and starts syncing the offline queue (M7-02).
 * Renders nothing and does its work after the page's `load` event, so it costs the first paint
 * nothing; the sync code is a separate chunk loaded only then.
 */
export function OfflineSupport() {
  useEffect(() => {
    let stop: (() => void) | undefined;
    let cancelled = false;
    const run = () => {
      const sw = "serviceWorker" in navigator ? navigator.serviceWorker : null;
      if (sw && SW_ENABLED) {
        sw.register("/sw.js", { scope: "/" }).catch(() => undefined);
      } else if (sw) {
        // Plain `next dev`: drop a worker left over from a production build on this origin.
        void sw.getRegistrations().then((all) => all.forEach((r) => void r.unregister()), () => undefined);
      }
      void import("@/lib/offline/sync").then(
        (m) => {
          if (!cancelled) stop = m.startSync();
        },
        () => undefined,
      );
    };
    if (document.readyState === "complete") run();
    else window.addEventListener("load", run, { once: true });
    return () => {
      cancelled = true;
      window.removeEventListener("load", run);
      stop?.();
    };
  }, []);
  return null;
}
