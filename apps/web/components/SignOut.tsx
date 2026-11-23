"use client";

import { Button } from "@tamka/ui";
import dynamic from "next/dynamic";
import { useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import styles from "./signout.module.css";

// Shown only when answers are still waiting to sync; loaded then.
const SignOutDialog = dynamic(() => import("./SignOutDialog").then((m) => m.SignOutDialog), { ssr: false });

type SignOutModule = typeof import("@/lib/offline/signout");

export const OFFLINE_COPY = "You're offline, so you're still signed in. Connect to the internet, then sign out.";
export const UNREACHABLE_COPY = "We couldn't reach Tamka, so you're still signed in and nothing on this device was deleted. Try again in a moment.";
export const KEPT_COPY = "You're still signed in. Your saved answers will be sent when you're back online.";

/**
 * Sign out (owner decision 2026-11-23: shared devices). Sends answers still queued offline first;
 * if some can't be sent, asks before discarding them; then signs out on the server and deletes the
 * offline queue, the lesson caches and the lesson results on this device (lib/offline/signout.ts,
 * loaded on press). Status goes to a polite live region; focus stays on the button.
 */
// A full page load on purpose: nothing of the signed-out learner stays in memory (module state,
// the router cache of server-rendered pages).
// eslint-disable-next-line @next/next/no-location-assign-relative-destination
const reloadHome = () => window.location.assign("/");

export function SignOut({ onSignedOut = reloadHome }: { onSignedOut?: () => void }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [confirm, setConfirm] = useState<string | null>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const mod = useRef<SignOutModule | null>(null);

  const load = async (): Promise<SignOutModule> => (mod.current ??= await import("@/lib/offline/signout"));

  const finish = async () => {
    setBusy(true);
    setMessage("Signing out…");
    try {
      await (await load()).signOutAndClear();
      setMessage("Signed out.");
      onSignedOut();
    } catch (e) {
      setBusy(false);
      setMessage(e instanceof ApiError ? "Signing out didn't work. Try again." : UNREACHABLE_COPY);
    }
  };

  const start = async () => {
    if (busy) return;
    if (navigator.onLine === false) {
      setMessage(OFFLINE_COPY);
      return;
    }
    setBusy(true);
    setMessage("Sending answers saved on this device…");
    try {
      const signout = await load();
      const pending = await signout.pendingBeforeSignOut();
      if (!signout.nothingPending(pending)) {
        setBusy(false);
        setMessage("");
        setConfirm(signout.describePending(pending));
        return;
      }
    } catch {
      setBusy(false);
      setMessage(UNREACHABLE_COPY);
      return;
    }
    await finish();
  };

  const close = (kept: boolean) => {
    setConfirm(null);
    if (kept) setMessage(KEPT_COPY);
    buttonRef.current?.focus();
  };

  return (
    <div className={styles.signOut}>
      <Button ref={buttonRef} block aria-disabled={busy || undefined} onClick={() => void start()}>
        Sign out
      </Button>
      <p className={styles.status} role="status">
        {message}
      </p>
      {confirm !== null ? (
        <SignOutDialog
          pending={confirm}
          onStay={() => close(true)}
          onDiscard={() => {
            close(false);
            void finish();
          }}
        />
      ) : null}
    </div>
  );
}
