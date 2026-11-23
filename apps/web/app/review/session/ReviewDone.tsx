"use client";


import Link from "next/link";
import { useEffect, useRef } from "react";
import { formatDuration } from "@/lib/lesson/result";
import { reviewHref } from "@/lib/review/api";
import type { ReviewCompleteResult } from "@/lib/review/types";
import styles from "./session.module.css";

const words = (n: number): string => `${n} ${n === 1 ? "word" : "words"}`;

/** The end of a review session (M4-02): the numbers come from POST /reviews/complete. */
export function ReviewDone({ result, lang }: { result: ReviewCompleteResult; lang: string }) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => headingRef.current?.focus(), []);

  return (
    <main id="main" className={styles.page}>
      <div className={styles.content}>
        <h1 ref={headingRef} tabIndex={-1} className={styles.title}>
          Review done
        </h1>
        <p className={styles.sub}>Each word now has a new date, timed just before you&apos;d forget it.</p>

        <dl className={styles.tiles}>
          <div className={styles.tile}>
            <dt>Reviewed</dt>
            <dd>{result.reviewed}</dd>
          </div>
          <div className={styles.tile}>
            <dt>Accuracy</dt>
            <dd className={styles.accuracy}>{Math.round(result.accuracy * 100)}%</dd>
          </div>
          <div className={styles.tile}>
            <dt>Time</dt>
            <dd>{formatDuration(result.duration_ms)}</dd>
          </div>
        </dl>

        <p className={styles.note} data-testid="still-due">
          {result.due_now > 0
            ? `${words(result.due_now)} still due. You can review them now or later today.`
            : "Nothing else is due. Your words are safe for now."}
        </p>
      </div>
      <div className={styles.actions}>
        <Link className="tk-btn tk-btn-primary tk-btn-block" href={reviewHref(lang)}>
          Continue
        </Link>
      </div>
    </main>
  );
}
