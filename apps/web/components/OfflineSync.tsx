"use client";

import { useEffect } from "react";

/**
 * Sends answers saved offline (M7-02): flushes the queue now and whenever the browser comes back
 * online. Mounted on /learn, where a returning learner lands (the lesson player syncs on its own).
 * The sync code is a separate chunk, loaded after the page's `load` event.
 */
export function OfflineSync() {
  useEffect(() => {
    let stop: (() => void) | undefined;
    let cancelled = false;
    const run = () => {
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
