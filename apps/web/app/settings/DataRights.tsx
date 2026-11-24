"use client";

import { Button, Icon } from "@tamka/ui";
import { useEffect, useId, useRef, useState } from "react";
import { DELETE_WORD, deleteAccount, downloadMyData, settingsErrorMessage } from "@/lib/settings/api";
import styles from "./settings.module.css";

// A full page load on purpose: nothing of the deleted account stays in memory.
// eslint-disable-next-line @next/next/no-location-assign-relative-destination
const goAway = () => window.location.assign("/settings?deleted=1");

/** Deletes what this device keeps for offline use (as Sign out does). Best effort. */
async function clearDevice(): Promise<void> {
  const [{ clearOfflineCaches, clearLessonStorage }, { defaultStore }] = await Promise.all([import("@/lib/offline/signout"), import("@/lib/offline/queue")]);
  await Promise.allSettled([defaultStore().clear(), clearOfflineCaches()]);
  clearLessonStorage();
}

/**
 * "Download my data" and "Delete account" (M8-03; docs/09 → User rights). Guests can download what
 * their guest session holds; only an account can be deleted.
 */
export function DataRights({ kind, onDeleted = goAway }: { kind: "guest" | "user"; onDeleted?: () => void }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [open, setOpen] = useState(false);
  const deleteRef = useRef<HTMLButtonElement>(null);

  const download = async () => {
    if (busy) return;
    setBusy(true);
    setMessage("Preparing your data…");
    try {
      await downloadMyData();
      setMessage("Your data is downloading.");
    } catch (e) {
      setMessage(settingsErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className={styles.row}>
        <div>
          <p className={styles.rowTitle}>Your data</p>
          <p className={styles.muted}>
            Everything Tamka holds about you as a JSON file: settings, courses, answers, memory{kind === "user" ? ", and reviews and recordings you've made" : ""}.
          </p>
        </div>
        <Button aria-disabled={busy || undefined} onClick={() => void download()}>
          <Icon name="chevron-down" />
          Download
        </Button>
      </div>
      <p className={styles.inlineStatus} role="status">
        {message}
      </p>
      {kind === "user" ? (
        <div className={styles.row}>
          <div>
            <p className={`${styles.rowTitle} ${styles.dangerTitle}`}>Delete account</p>
            <p className={styles.muted}>Deletes your account, email and progress now. Approved review work stays, without your name.</p>
          </div>
          <Button ref={deleteRef} className={styles.dangerButton} onClick={() => setOpen(true)}>
            Delete…
          </Button>
        </div>
      ) : (
        <p className={styles.muted}>Guest progress is deleted after 180 days without use. Save your progress to get an account you can delete at any time.</p>
      )}
      {open ? (
        <DeleteDialog
          onCancel={() => {
            setOpen(false);
            deleteRef.current?.focus();
          }}
          onDeleted={onDeleted}
        />
      ) : null}
    </>
  );
}

/**
 * The confirm step: an alertdialog. Focus starts on "Keep my account" (the safe choice), Tab stays
 * inside, Escape cancels. Deleting needs the word typed.
 */
function DeleteDialog({ onCancel, onDeleted }: { onCancel: () => void; onDeleted: () => void }) {
  const id = useId();
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const keepRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const ready = typed.trim().toLowerCase() === DELETE_WORD;

  useEffect(() => {
    keepRef.current?.focus();
  }, []);

  const confirm = async () => {
    if (!ready || busy) return;
    setBusy(true);
    setError("");
    try {
      await deleteAccount(typed.trim());
      await clearDevice().catch(() => undefined);
      onDeleted();
    } catch (e) {
      setBusy(false);
      setError(settingsErrorMessage(e));
    }
  };

  return (
    <div className={styles.backdrop}>
      <div
        ref={dialogRef}
        className={styles.dialog}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={`${id}-title`}
        aria-describedby={`${id}-desc`}
        onKeyDown={(e) => {
          if (e.key === "Escape" && !busy) {
            e.preventDefault();
            onCancel();
          } else if (e.key === "Tab") {
            const items = [...(dialogRef.current?.querySelectorAll<HTMLElement>("button, input") ?? [])].filter((el) => !(el as HTMLButtonElement).disabled);
            const first = items[0];
            const last = items[items.length - 1];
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
        <h2 id={`${id}-title`}>Delete your account?</h2>
        <div id={`${id}-desc`} className={styles.dialogText}>
          <p>This can&apos;t be undone. Right away:</p>
          <ul>
            <li>your email, settings, courses and progress are deleted, and you&apos;re signed out everywhere;</li>
            <li>voice recordings you made are deleted;</li>
            <li>reviews you made and answers you gave stay, without your name, so the course and its numbers stay right.</li>
          </ul>
          <p>Encrypted backups keep a copy for up to 6 months, then it is gone. You can sign up again with the same email.</p>
        </div>
        <label className={styles.confirmLabel} htmlFor={`${id}-confirm`}>
          Type “{DELETE_WORD}” to confirm
        </label>
        <input
          id={`${id}-confirm`}
          className="tk-input"
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          value={typed}
          onChange={(e) => setTyped(e.currentTarget.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void confirm();
          }}
        />
        {error ? (
          <p role="alert" className={styles.alert}>
            {error}
          </p>
        ) : null}
        <div className={styles.dialogActions}>
          <Button ref={keepRef} variant="primary" block disabled={busy} onClick={onCancel}>
            Keep my account
          </Button>
          <Button block className={styles.dangerButton} disabled={!ready || busy} onClick={() => void confirm()}>
            {busy ? "Deleting…" : "Delete my account"}
          </Button>
        </div>
      </div>
    </div>
  );
}
