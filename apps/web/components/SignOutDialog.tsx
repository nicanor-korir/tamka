"use client";

import { Button } from "@tamka/ui";
import { useEffect, useRef } from "react";
import styles from "./signout.module.css";

/**
 * "Sign out and discard N unsynced answers?" (owner decision 2026-11-23). An alertdialog: focus
 * starts on the safe choice, Tab stays inside, Escape keeps the answers. The caller returns focus
 * to its Sign out button on close.
 */
export function SignOutDialog({ pending, onStay, onDiscard }: { pending: string; onStay: () => void; onDiscard: () => void }) {
  const stayRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    stayRef.current?.focus();
  }, []);

  return (
    <div className={styles.backdrop}>
      <div
        ref={dialogRef}
        className={styles.dialog}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="signout-title"
        aria-describedby="signout-desc"
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            onStay();
          } else if (e.key === "Tab") {
            const buttons = [...(dialogRef.current?.querySelectorAll<HTMLButtonElement>("button") ?? [])];
            const first = buttons[0];
            const last = buttons[buttons.length - 1];
            if (e.shiftKey && document.activeElement === first) {
              e.preventDefault();
              last?.focus();
            } else if (!e.shiftKey && document.activeElement === last) {
              e.preventDefault();
              first?.focus();
            }
          }
        }}
      >
        <h2 id="signout-title">Sign out and discard {pending}?</h2>
        <p id="signout-desc">
          They&apos;re saved only on this device, and we couldn&apos;t send them to Tamka just now. Signing out deletes them, along with
          the lessons saved for offline use.
        </p>
        <div className={styles.actions}>
          <Button ref={stayRef} variant="primary" block onClick={onStay}>
            Stay signed in
          </Button>
          <Button block onClick={onDiscard}>
            Sign out and discard
          </Button>
        </div>
      </div>
    </div>
  );
}
