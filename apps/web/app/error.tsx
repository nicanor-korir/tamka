"use client";

import { useEffect } from "react";
import styles from "./not-found.module.css";

/**
 * A page that failed to render (M7-03). Says so, offers a retry and a way on, and reports the
 * error's message (with the route and release, nothing else) through the layout's inline global
 * handler (`window.__tamkaReportError`, lib/observability/errorBeacon.ts).
 *
 * Minimal on purpose: as the root error boundary it ships with every route, the lesson route
 * included (M7-02 budget: 150 KB). So no `next/link` (a plain link: a full page load is the right
 * way out of a broken page anyway), no @tamka/ui and no imports beyond React, which every route
 * already loads; only tokens via the 404 page's CSS module and the global `tk-btn` classes.
 */
export default function RouteError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    const report = (window as { __tamkaReportError?: (kind: "render", message: string) => void }).__tamkaReportError;
    report?.("render", error.message || (error.digest ? `digest ${error.digest}` : "render error"));
  }, [error]);
  return (
    <main id="main" className={styles.page}>
      <h1 className={styles.title}>Something went wrong</h1>
      <p className={styles.text}>This page hit an error on our side. We&apos;ve been told; what you typed wasn&apos;t sent.</p>
      <div className={styles.actions}>
        <button type="button" className="tk-btn tk-btn-primary" onClick={reset}>
          Try again
        </button>
        <a className="tk-btn tk-btn-ghost" href="/learn">
          Go to your lessons
        </a>
      </div>
    </main>
  );
}
