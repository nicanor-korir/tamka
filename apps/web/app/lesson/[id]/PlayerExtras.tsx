"use client";

/**
 * Parts of the player that show only after a deliberate action or at the very end (M7-02 JS budget:
 * loaded on demand, not in a lesson's first load): the quit dialog and the offline end state.
 */
import { Banner, Button } from "@tamka/ui";
import Link from "next/link";
import { useEffect, useRef } from "react";
import { OFFLINE_DONE_COPY, SYNC_FAILED_COPY, SYNCED_COPY } from "@/lib/lesson/offline-copy";
import styles from "./lesson.module.css";

/** The end of a lesson finished offline (M7-02): honest about what's pending; no invented numbers. */
export function OfflineDone({ state, lessonId, exit }: { state: "pending" | "synced" | "failed"; lessonId: string; exit: string }) {
  const lessonHref = `/lesson/${encodeURIComponent(lessonId)}`;
  return (
    <>
      <h1 className={styles.prompt}>Lesson finished</h1>
      {state === "failed" ? (
        <Banner tone="error">{SYNC_FAILED_COPY}</Banner>
      ) : (
        <p role="status" className={styles.instruction}>
          {state === "pending" ? OFFLINE_DONE_COPY : SYNCED_COPY}
        </p>
      )}
      {state === "synced" ? (
        <Link className="tk-btn tk-btn-primary tk-btn-block" href={`${lessonHref}/done`}>
          See your results
        </Link>
      ) : state === "failed" ? (
        <Link className="tk-btn tk-btn-primary tk-btn-block" href={lessonHref}>
          Play this lesson
        </Link>
      ) : null}
      <Link className={state === "pending" ? "tk-btn tk-btn-primary tk-btn-block" : "tk-btn tk-btn-block"} href={exit}>
        Back to your path
      </Link>
    </>
  );
}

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
