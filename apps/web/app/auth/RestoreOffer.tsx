"use client";

import { Button, Icon } from "@tamka/ui";
import { useEffect, useRef, useState } from "react";
import { getJson } from "@/lib/api/client";
import { deletionDate, forgetRestore, restoreAccount, settingsErrorMessage, syncAppearanceOnSignIn } from "@/lib/settings/api";
import styles from "@/app/save/save.module.css";

/** M8-03: the account's theme and motion come to this device (or this device's go to the account, where it has none). Best effort. */
export const syncAppearance = (): Promise<void> =>
  getJson<{ settings?: Record<string, unknown> }>("/me")
    .then((me) => syncAppearanceOnSignIn(me.settings ?? {}))
    .catch(() => undefined);

/**
 * Signed in to an account scheduled for deletion (M8-03; owner 2026-11-24: 30 days to change your
 * mind), by magic link or by phone (M8-05). Restore brings everything back and signs this browser
 * in; "Keep it scheduled" leaves.
 */
export function RestoreOffer({ due, onRestored, onKept }: { due: string; onRestored: () => Promise<void>; onKept: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const date = deletionDate(due);

  useEffect(() => {
    heading.current?.focus();
  }, []);

  const act = async (work: () => Promise<void>, then: () => void | Promise<void>) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await work();
      await then();
    } catch (e) {
      setBusy(false);
      setError(settingsErrorMessage(e));
    }
  };

  return (
    <main id="main" className={styles.page} data-restore-offer="">
      <div className={styles.content}>
        <span className={styles.badge} data-tone="amber" aria-hidden="true">
          <Icon name="clock" />
        </span>
        <h1 ref={heading} tabIndex={-1} className={styles.title}>
          Restore your account?
        </h1>
        <p className={styles.sub}>
          Your account is scheduled for deletion on <b>{date}</b>. Restore it?
        </p>
        <p className={styles.fine}>Restoring brings everything back as it was: your courses, progress and settings. You&apos;ll be signed in.</p>
        {error ? (
          <p role="alert" className={styles.sub}>
            {error}
          </p>
        ) : null}
      </div>
      <div className={styles.actions}>
        <Button variant="primary" block disabled={busy} aria-busy={busy || undefined} onClick={() => void act(restoreAccount, onRestored)}>
          {busy ? "Restoring…" : "Restore my account"}
        </Button>
        <Button block disabled={busy} onClick={() => void act(forgetRestore, onKept)}>
          Keep it scheduled
        </Button>
      </div>
    </main>
  );
}
