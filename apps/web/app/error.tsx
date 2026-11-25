"use client";

import Link from "next/link";
import { useEffect } from "react";
import { reportRenderError } from "@/lib/observability/errorBeacon";
import styles from "./not-found.module.css";

/**
 * A page that failed to render (M7-03). Says so, offers a retry and a way on, and reports the
 * error's message (with the route and release, nothing else) through the layout's global handler
 * (lib/observability/errorBeacon.ts). Kept small: it loads with every route.
 */
export default function RouteError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    reportRenderError(error.message || (error.digest ? `digest ${error.digest}` : "render error"));
  }, [error]);
  return (
    <main id="main" className={styles.page}>
      <h1 className={styles.title}>Something went wrong</h1>
      <p className={styles.text}>This page hit an error on our side. We&apos;ve been told; what you typed wasn&apos;t sent.</p>
      <div className={styles.actions}>
        <button type="button" className="tk-btn tk-btn-primary" onClick={reset}>
          Try again
        </button>
        <Link className="tk-btn tk-btn-ghost" href="/learn">
          Go to your lessons
        </Link>
      </div>
    </main>
  );
}
