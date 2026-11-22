"use client";

import { Banner } from "@tamka/ui";
import { useRef, useState } from "react";
import { markSeen } from "@/lib/trust/api";
import type { Notification } from "@/lib/trust/types";
import styles from "./trust.module.css";

/**
 * In-app notes (M5-04): "a reviewer fixed the thing you reported". Each is a dismissible Banner with
 * the API's message; Dismiss hides it at once and marks it seen (POST /notifications/seen). A failed
 * call is harmless: the note comes back next visit.
 */
export function Notes({ notifications }: { notifications: Notification[] }) {
  const [shown, setShown] = useState(notifications);
  const ref = useRef<HTMLElement>(null);
  if (notifications.length === 0) return null;

  const dismiss = (id: string) => {
    const rest = shown.filter((n) => n.id !== id);
    setShown(rest);
    void markSeen([id]).catch(() => undefined);
    // Keep keyboard focus nearby: the next note's Dismiss, or the region itself.
    requestAnimationFrame(() => {
      const next = ref.current?.querySelector<HTMLButtonElement>("button");
      (next ?? ref.current)?.focus();
    });
  };

  return (
    <section ref={ref} className={styles.notes} aria-label="Updates on your reports" tabIndex={-1}>
      {shown.map((n) => (
        <Banner
          key={n.id}
          tone={n.resolution === "kept" ? "info" : "success"}
          action={
            <button type="button" className={styles.dismiss} onClick={() => dismiss(n.id)} aria-label={`Dismiss: ${n.message}`}>
              Dismiss
            </button>
          }
        >
          {n.message}
        </Banner>
      ))}
      {shown.length === 0 ? <p className="visually-hidden">All caught up.</p> : null}
    </section>
  );
}
