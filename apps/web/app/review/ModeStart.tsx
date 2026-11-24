"use client";

import Link from "next/link";
import { useState } from "react";
import { sessionHref } from "@/lib/review/api";
import type { ReviewMode } from "@/lib/review/types";
import styles from "./review.module.css";

const MODES: Array<{ mode: ReviewMode; label: string }> = [
  { mode: "mixed", label: "Mixed" },
  { mode: "listening", label: "Listening" },
];

/**
 * The review type (Speaking is v2, so it isn't offered) and Start review. `initial` comes from
 * `?mode=` (Mixed by default); without JS the link starts that mode.
 */
export function ModeStart({ lang, minutes, initial = "mixed" }: { lang: string; minutes: number; initial?: ReviewMode }) {
  const [mode, setMode] = useState<ReviewMode>(initial);
  return (
    <div className={styles.start}>
      <div className={styles.segments} role="group" aria-label="Review type">
        {MODES.map((m) => (
          <button key={m.mode} type="button" className={styles.segment} aria-pressed={mode === m.mode} onClick={() => setMode(m.mode)}>
            {m.label}
          </button>
        ))}
      </div>
      <Link className={`tk-btn tk-btn-primary ${styles.startBtn}`} href={sessionHref(lang, mode)}>
        Start review · {minutes} min
      </Link>
    </div>
  );
}
