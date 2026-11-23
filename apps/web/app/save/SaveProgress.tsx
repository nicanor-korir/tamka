"use client";

import { Banner, Button, Icon } from "@tamka/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { looksLikeEmail, magicLinkErrorMessage, normaliseEmail, requestMagicLink } from "@/lib/auth";
import styles from "./save.module.css";

export interface SaveProgressProps {
  /** Current streak in days (0 when there's none or no session). */
  streak: number;
  /** The signed-in user's email, or null for guests and visitors. */
  signedInAs: string | null;
  /** Arrived from "Log in" rather than from a finished lesson. */
  login?: boolean;
}

type Phase = { kind: "form"; error: string | null; sending: boolean } | { kind: "sent"; email: string };

/** Save progress (design/SCREENS.md → Save progress), email magic link only. */
export function SaveProgress({ streak, signedInAs, login = false }: SaveProgressProps) {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [phase, setPhase] = useState<Phase>({ kind: "form", error: null, sending: false });
  const sentHeading = useRef<HTMLHeadingElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const errorId = useId();
  const hintId = useId();

  useEffect(() => {
    if (phase.kind === "sent") sentHeading.current?.focus();
  }, [phase.kind]);

  const maybeLater = () => {
    if (window.history.length > 1) router.back();
    else router.push("/learn");
  };

  if (signedInAs !== null) {
    return (
      <main id="main" className={styles.page}>
        <div className={styles.content}>
          <span className={styles.badge} data-tone="leaf" aria-hidden="true">
            <Icon name="success" />
          </span>
          <h1 className={styles.title}>Your progress is saved</h1>
          <p className={styles.sub}>{signedInAs ? `You're signed in as ${signedInAs}.` : "You're signed in."} Pick up on any device with the same email.</p>
        </div>
        <div className={styles.actions}>
          <Link className="tk-btn tk-btn-primary tk-btn-block" href="/learn">
            Continue learning
          </Link>
        </div>
      </main>
    );
  }

  if (phase.kind === "sent") {
    return (
      <main id="main" className={styles.page}>
        <div className={styles.content}>
          <span className={styles.badge} data-tone="voice" aria-hidden="true">
            <Icon name="mail" />
          </span>
          <h1 ref={sentHeading} tabIndex={-1} className={styles.title}>
            Check your email
          </h1>
          <p className={styles.sub} role="status">
            We sent a sign-in link to <b>{phase.email}</b>. It works once, for 15 minutes, on any device.
          </p>
          <p className={styles.fine}>No email? Check your spam folder, or ask for another link.</p>
        </div>
        <div className={styles.actions}>
          <Link className="tk-btn tk-btn-primary tk-btn-block" href="/learn">
            Back to learning
          </Link>
          <Button
            variant="ghost"
            block
            onClick={() => {
              setPhase({ kind: "form", error: null, sending: false });
            }}
          >
            Use a different email
          </Button>
        </div>
      </main>
    );
  }

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (phase.sending) return;
    const value = normaliseEmail(email);
    if (!looksLikeEmail(value)) {
      setPhase({ kind: "form", error: "Enter an email address, like name@example.com.", sending: false });
      inputRef.current?.focus();
      return;
    }
    setPhase({ kind: "form", error: null, sending: true });
    try {
      await requestMagicLink(value);
      setPhase({ kind: "sent", email: value });
    } catch (error) {
      setPhase({ kind: "form", error: magicLinkErrorMessage(error), sending: false });
    }
  };

  const title = login ? "Log in to Tamka" : streak > 0 ? "Keep your streak going" : "Save your progress";
  const sub = login
    ? "We'll email you a sign-in link. No password needed."
    : streak > 0
      ? `You're on a ${streak}-day streak. Save your progress so it's here tomorrow, on any device.`
      : "Save your progress so it's here tomorrow, on any device.";

  return (
    <main id="main" className={styles.page}>
      <div className={styles.content}>
        <span className={styles.badge} data-tone="amber" aria-hidden="true">
          <Icon name="flame" />
        </span>
        <h1 className={styles.title}>{title}</h1>
        <p className={styles.sub}>{sub}</p>
      </div>

      <form className={styles.form} onSubmit={submit} noValidate>
        <label className={styles.label} htmlFor="save-email">
          Email
        </label>
        <input
          ref={inputRef}
          id="save-email"
          className="tk-input"
          type="email"
          name="email"
          autoComplete="email"
          inputMode="email"
          spellCheck={false}
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          aria-invalid={phase.error ? true : undefined}
          aria-describedby={phase.error ? `${errorId} ${hintId}` : hintId}
        />
        <p id={hintId} className={styles.fine}>
          We&apos;ll send a link that signs you in. We only use your email for that.
        </p>
        {phase.error ? (
          <div id={errorId}>
            <Banner tone="error">{phase.error}</Banner>
          </div>
        ) : null}
        <Button type="submit" variant="primary" block className={styles.submit} disabled={phase.sending} aria-busy={phase.sending || undefined}>
          <Icon name="mail" />
          {phase.sending ? "Sending…" : "Send me a link"}
        </Button>
        <Button variant="ghost" block onClick={maybeLater}>
          Maybe later
        </Button>
      </form>
    </main>
  );
}
