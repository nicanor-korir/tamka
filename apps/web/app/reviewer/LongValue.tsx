"use client";

import { useEffect, useState } from "react";
import styles from "./reviewer.module.css";

/** A token with no spaces this long (a sha256, a batch id) is shortened, with a Copy button. */
export const LONG_VALUE = 24;
export const isLongToken = (v: string): boolean => v.length > LONG_VALUE && !/\s/.test(v);

/**
 * A long machine value on a card (R-10: the demo's "Prompt template sha256" ran past the card's
 * edge). It's truncated with an ellipsis inside the card, its full text in `title`, and a Copy
 * button (44px) copies it; a polite status says when it's copied.
 */
export function LongValue({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const t = window.setTimeout(() => setCopied(false), 2000);
    return () => window.clearTimeout(t);
  }, [copied]);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch {
      // No clipboard (insecure context, or permission refused): the value is still selectable.
    }
  };
  return (
    <span className={styles.long}>
      <code className={styles.longText} title={value} data-long-value>
        {value}
      </code>
      {/* The visible text stays "Copy" so it's always part of the accessible name. */}
      <button type="button" className={`tk-btn ${styles.copy}`} aria-label={`Copy ${label.toLowerCase()}`} onClick={() => void copy()}>
        Copy
      </button>
      <span className={styles.copied} role="status">
        {copied ? "Copied" : ""}
      </span>
    </span>
  );
}
