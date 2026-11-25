"use client";

import { Button } from "@tamka/ui";
import Link from "next/link";
import { useState } from "react";
import { phoneErrorMessage, removePhone } from "@/lib/phone";
import styles from "./settings.module.css";

/**
 * The account's sign-in phone number (M8-05), masked, with Remove; the account keeps at least one
 * way to sign in, so a phone-only account can't remove it (`409 last_sign_in_method`). Without a
 * number, and with phone sign-in on, a link to add one (`/save?intent=phone`).
 */
export function PhoneRow({ phone, canAdd, hasEmail }: { phone: string | null; canAdd: boolean; hasEmail: boolean }) {
  const [current, setCurrent] = useState(phone);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  const remove = async () => {
    if (busy) return;
    setBusy(true);
    setMessage("");
    try {
      await removePhone();
      setCurrent(null);
      setMessage("Phone number removed. Sign in with your email from now on.");
    } catch (e) {
      setMessage(phoneErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  if (!current && !canAdd) {
    return message ? (
      <p className={styles.inlineStatus} role="status">
        {message}
      </p>
    ) : null;
  }

  return (
    <>
      <div className={styles.row} data-phone-row="">
        <div>
          <p className={styles.rowTitle}>Phone number</p>
          <p className={styles.muted}>
            {current
              ? hasEmail
                ? "Used to sign in with a code we text you. Tamka never calls or texts you anything else."
                : "How you sign in: we text you a code. Tamka never calls or texts you anything else."
              : "Sign in with a code we text you, as well as with your email."}
          </p>
        </div>
        {current ? (
          <span className={styles.rowActions}>
            <span className={styles.value}>{current}</span>
            <Button aria-disabled={busy || undefined} onClick={() => void remove()} aria-label="Remove phone number">
              Remove
            </Button>
          </span>
        ) : (
          <Link className="tk-btn" href="/save?intent=phone">
            Add a phone number
          </Link>
        )}
      </div>
      <p className={styles.inlineStatus} role="status">
        {message}
      </p>
    </>
  );
}
