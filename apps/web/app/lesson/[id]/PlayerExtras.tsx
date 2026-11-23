"use client";

/**
 * Parts of the player that show only after a deliberate action or at the very end (M7-02 JS budget:
 * loaded on demand, not in a lesson's first load): the quit dialog.
 */
import { Button } from "@tamka/ui";
import { useEffect, useRef } from "react";
import styles from "./lesson.module.css";

export function QuitDialog({ noun, onStay, onQuit }: { noun: string; onStay: () => void; onQuit: () => void }) {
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
        aria-labelledby="quit-title"
        aria-describedby="quit-desc"
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            onStay();
          } else if (e.key === "Tab") {
            // Keep focus inside the dialog.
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
        <h2 id="quit-title">Quit this {noun}?</h2>
        <p id="quit-desc">
          {noun === "review"
            ? "Answers you've checked are saved. Words you didn't get to stay due."
            : "Answers you've checked are saved. You'll start this lesson from the beginning next time."}
        </p>
        <div className={styles.dialogActions}>
          <Button ref={stayRef} variant="primary" block onClick={onStay}>
            Keep learning
          </Button>
          <Button block onClick={onQuit}>
            Quit {noun}
          </Button>
        </div>
      </div>
    </div>
  );
}
