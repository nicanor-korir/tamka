"use client";

import { Button, Icon } from "@tamka/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ApiError, getJson } from "@/lib/api/client";
import { verifyMagicLink, type VerifyResult } from "@/lib/auth";
import { deletionDate, forgetRestore, restoreAccount, settingsErrorMessage, syncAppearanceOnSignIn } from "@/lib/settings/api";
import styles from "@/app/save/save.module.css";

type Phase = "verifying" | "done" | "invalid" | "failed" | "restore";

/**
 * The token is single-use, so each token is verified at most once per page load, even when React
 * runs effects twice (Strict Mode) or the learner retries after a network error that succeeded.
 */
const inflight = new Map<string, Promise<VerifyResult>>();
function verifyOnce(token: string): Promise<VerifyResult> {
  let p = inflight.get(token);
  if (!p) {
    p = verifyMagicLink(token);
    inflight.set(token, p);
    // A network failure may be retried; an answer from the API is final.
    p.catch((e: unknown) => {
      if (!(e instanceof ApiError)) inflight.delete(token);
    });
  }
  return p;
}

/** Exported for tests. */
export const __resetVerifyCache = (): void => inflight.clear();

/** M8-03: the account's theme and motion come to this device (or this device's go to the account, where it has none). Best effort. */
const syncAppearance = () =>
  getJson<{ settings?: Record<string, unknown> }>("/me")
    .then((me) => syncAppearanceOnSignIn(me.settings ?? {}))
    .catch(() => undefined);

/**
 * Verifies the magic link, then goes to `next` (default /learn; a reviewer invitation opens
 * /reviewer). Invalid or expired links offer a new one. An account scheduled for deletion (M8-03)
 * isn't signed in: the page offers to restore it first.
 */
export function AuthCallback({ token, next = "/learn" }: { token: string | null; next?: string }) {
  const router = useRouter();
  const [phase, setPhase] = useState<Phase>(token ? "verifying" : "invalid");
  const [attempt, setAttempt] = useState(0);
  const [due, setDue] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    let live = true;
    verifyOnce(token).then(
      async (result) => {
        if (!live) return;
        if (result.scheduled_deletion) {
          setDue(result.scheduled_deletion.due_at);
          setPhase("restore");
          return;
        }
        setPhase("done");
        await syncAppearance();
        router.replace(next);
      },
      (e: unknown) => {
        if (!live) return;
        setPhase(e instanceof ApiError && e.status >= 400 && e.status < 500 ? "invalid" : "failed");
      },
    );
    return () => {
      live = false;
    };
  }, [token, attempt, router, next]);

  if (phase === "restore" && due) {
    return (
      <RestoreOffer
        due={due}
        onRestored={async () => {
          await syncAppearance();
          router.replace(next);
        }}
        onKept={() => router.replace("/")}
      />
    );
  }

  if (phase === "verifying" || phase === "done") {
    return (
      <main id="main" className={styles.page}>
        <div className={styles.content}>
          <span className={styles.badge} data-tone={phase === "done" ? "leaf" : "voice"} aria-hidden="true">
            <Icon name={phase === "done" ? "success" : "mail"} />
          </span>
          <h1 className={styles.title}>{phase === "done" ? "You're signed in" : "Signing you in"}</h1>
          <p className={styles.sub} role="status">
            {phase === "done" ? (next.startsWith("/reviewer") ? "Taking you to the reviewer desk…" : "Taking you to your path…") : "Checking your link…"}
          </p>
        </div>
      </main>
    );
  }

  if (phase === "failed") {
    return (
      <main id="main" className={styles.page}>
        <div className={styles.content}>
          <span className={styles.badge} data-tone="amber" aria-hidden="true">
            <Icon name="warning" />
          </span>
          <h1 className={styles.title}>We couldn&apos;t sign you in</h1>
          <p className={styles.sub} role="alert">
            Tamka isn&apos;t answering right now. Your link still works for a few minutes.
          </p>
        </div>
        <div className={styles.actions}>
          <Button
            variant="primary"
            block
            onClick={() => {
              setPhase("verifying");
              setAttempt((n) => n + 1);
            }}
          >
            Try again
          </Button>
        </div>
      </main>
    );
  }

  return (
    <main id="main" className={styles.page}>
      <div className={styles.content}>
        <span className={styles.badge} data-tone="clay" aria-hidden="true">
          <Icon name="clock" />
        </span>
        <h1 className={styles.title}>This link has expired</h1>
        <p className={styles.sub} role="alert">
          Sign-in links work once, for 15 minutes. Ask for a new one and open the newest email.
        </p>
      </div>
      <div className={styles.actions}>
        <Link className="tk-btn tk-btn-primary tk-btn-block" href="/save?intent=login">
          Send me a new link
        </Link>
      </div>
    </main>
  );
}

/**
 * Signed in to an account scheduled for deletion (M8-03; owner 2026-11-24: 30 days to change your
 * mind). Restore brings everything back and signs this browser in; "Keep it scheduled" leaves.
 */
function RestoreOffer({ due, onRestored, onKept }: { due: string; onRestored: () => Promise<void>; onKept: () => void }) {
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
