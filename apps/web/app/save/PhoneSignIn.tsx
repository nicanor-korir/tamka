"use client";

import { Banner, Button, Icon } from "@tamka/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { RestoreOffer, syncAppearance } from "@/app/auth/RestoreOffer";
import { CODE_LENGTH, codeDigits, formatPhone, looksLikePhone, phoneErrorMessage, phoneHint, requestPhoneCode, verifyPhoneCode } from "@/lib/phone";
import styles from "./save.module.css";

/** A phone handset (the design's "Continue with phone number"), drawn like @tamka/ui's icons. Local to /save. */
export function PhoneIcon() {
  return (
    <svg className="tk-ico" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <rect x="6" y="2" width="12" height="20" rx="2.5" />
      <path d="M11 18h2" />
    </svg>
  );
}

type Step =
  | { kind: "number" }
  | { kind: "code"; phone: string; resendAt: number }
  | { kind: "done" }
  | { kind: "restore"; due: string };

export interface PhoneSignInProps {
  /** Country calling codes a code can be texted to (GET /v1/auth/methods). */
  countries: string[];
  /** `add`: a signed-in account adds a sign-in number (from /settings). */
  mode?: "sign-in" | "add";
  /** Where to go once signed in (or once the number is added). */
  next?: string;
  /** "Use email instead": back to the email form. */
  onCancel?: () => void;
}

const seconds = (ms: number) => Math.max(0, Math.ceil(ms / 1000));
const clock = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

/**
 * Sign in with a phone number and a 6-digit code sent by text (M8-05; design: "Save progress — sign
 * up with phone"). The code works only in this browser, once, for 10 minutes; a new one can be
 * asked for after a minute. An account scheduled for deletion is offered a restore, as with email.
 */
export function PhoneSignIn({ countries, mode = "sign-in", next = mode === "add" ? "/settings#account" : "/learn", onCancel }: PhoneSignInProps) {
  const router = useRouter();
  const [step, setStep] = useState<Step>({ kind: "number" });
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const heading = useRef<HTMLHeadingElement>(null);
  const phoneRef = useRef<HTMLInputElement>(null);
  const codeRef = useRef<HTMLInputElement>(null);
  const ids = { phone: useId(), phoneHint: useId(), code: useId(), codeHint: useId(), error: useId() };

  // Each step's heading takes focus, so screen readers hear where they are.
  useEffect(() => {
    if (step.kind === "number" || step.kind === "code" || step.kind === "done") heading.current?.focus();
  }, [step.kind]);

  // The resend timer ticks only while it runs.
  const resendAt = step.kind === "code" ? step.resendAt : 0;
  useEffect(() => {
    if (!resendAt || Date.now() >= resendAt) return;
    const timer = window.setInterval(() => {
      setNow(Date.now());
      if (Date.now() >= resendAt) window.clearInterval(timer);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [resendAt]);

  const finish = async (phoneE164: string, value: string) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await verifyPhoneCode(phoneE164, value);
      if (result.scheduled_deletion) {
        setStep({ kind: "restore", due: result.scheduled_deletion.due_at });
        return;
      }
      setStep({ kind: "done" });
      if (mode === "sign-in") await syncAppearance();
      router.replace(next);
    } catch (e) {
      setError(phoneErrorMessage(e));
      setCode("");
      codeRef.current?.focus();
    } finally {
      setBusy(false);
    }
  };

  // Android Chrome reads the code from the text (its last line is "@host #code"; WebOTP).
  const codePhone = step.kind === "code" ? step.phone : null;
  useEffect(() => {
    if (!codePhone || typeof window === "undefined" || !("OTPCredential" in window)) return;
    const abort = new AbortController();
    const options = { otp: { transport: ["sms"] }, signal: abort.signal } as unknown as CredentialRequestOptions;
    navigator.credentials
      .get(options)
      .then((credential) => {
        const got = codeDigits((credential as unknown as { code?: string } | null)?.code ?? "");
        if (got.length === CODE_LENGTH) {
          setCode(got);
          void finish(codePhone, got);
        }
      })
      .catch(() => undefined);
    return () => abort.abort();
    // `finish` changes every render; the request belongs to this number's code step only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [codePhone]);

  const send = async (e?: FormEvent<HTMLFormElement>) => {
    e?.preventDefault();
    if (busy) return;
    if (!looksLikePhone(phone)) {
      setError("Enter your mobile number, like 0712 345 678.");
      phoneRef.current?.focus();
      return;
    }
    setBusy(true);
    setError("");
    try {
      const sent = await requestPhoneCode(phone.normalize("NFKC").trim());
      setCode("");
      setNotice("");
      setNow(Date.now());
      setStep({ kind: "code", phone: sent.phone, resendAt: Date.now() + sent.resend_after_s * 1000 });
    } catch (err) {
      setError(phoneErrorMessage(err));
      phoneRef.current?.focus();
    } finally {
      setBusy(false);
    }
  };

  const resend = async (phoneE164: string) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const sent = await requestPhoneCode(phoneE164);
      setCode("");
      setNow(Date.now());
      setStep({ kind: "code", phone: sent.phone, resendAt: Date.now() + sent.resend_after_s * 1000 });
      setNotice("We sent a new code. Only the newest one works.");
      codeRef.current?.focus();
    } catch (err) {
      setError(phoneErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (step.kind === "restore") {
    return (
      <RestoreOffer
        due={step.due}
        onRestored={async () => {
          await syncAppearance();
          router.replace(next);
        }}
        onKept={() => router.replace("/")}
      />
    );
  }

  if (step.kind === "done") {
    return (
      <main id="main" className={styles.page}>
        <div className={styles.content}>
          <span className={styles.badge} data-tone="leaf" aria-hidden="true">
            <Icon name="success" />
          </span>
          <h1 ref={heading} tabIndex={-1} className={styles.title}>
            {mode === "add" ? "Phone number added" : "You're signed in"}
          </h1>
          <p className={styles.sub} role="status">
            {mode === "add" ? "Taking you back to your settings…" : "Taking you to your path…"}
          </p>
        </div>
      </main>
    );
  }

  const errorBanner = error ? (
    <div id={ids.error}>
      <Banner tone="error">{error}</Banner>
    </div>
  ) : null;

  if (step.kind === "code") {
    const wait = seconds(step.resendAt - now);
    const submitCode = (e: FormEvent<HTMLFormElement>) => {
      e.preventDefault();
      if (code.length !== CODE_LENGTH) {
        setError(`Enter the ${CODE_LENGTH}-digit code from the text.`);
        codeRef.current?.focus();
        return;
      }
      void finish(step.phone, code);
    };
    return (
      <main id="main" className={styles.page} data-phone-step="code">
        <div className={styles.content}>
          <span className={styles.badge} data-tone="voice" aria-hidden="true">
            <PhoneIcon />
          </span>
          <h1 ref={heading} tabIndex={-1} className={styles.title}>
            Enter your code
          </h1>
          <p className={styles.sub}>
            We texted a {CODE_LENGTH}-digit code to <b>{formatPhone(step.phone)}</b>. It works once, for 10 minutes, in this browser.
          </p>
        </div>

        <form className={styles.form} onSubmit={submitCode} noValidate>
          <label className={styles.label} htmlFor={ids.code}>
            {CODE_LENGTH}-digit code
          </label>
          <input
            ref={codeRef}
            id={ids.code}
            className={`tk-input ${styles.code}`}
            type="text"
            name="code"
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="[0-9]*"
            spellCheck={false}
            required
            value={code}
            onChange={(e) => setCode(codeDigits(e.target.value))}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${ids.error} ${ids.codeHint}` : ids.codeHint}
          />
          <p id={ids.codeHint} className={styles.fine}>
            No text after a minute? Check the number, or send a new code.
          </p>
          <p className={styles.fine} role="status">
            {notice}
          </p>
          {errorBanner}
          <Button type="submit" variant="primary" block className={styles.submit} disabled={busy} aria-busy={busy || undefined}>
            {busy ? "Checking…" : mode === "add" ? "Add this number" : "Sign in"}
          </Button>
          <Button block disabled={busy || wait > 0} onClick={() => void resend(step.phone)}>
            {wait > 0 ? `Send a new code in ${clock(wait)}` : "Send a new code"}
          </Button>
          <Button
            variant="ghost"
            block
            onClick={() => {
              setError("");
              setNotice("");
              setStep({ kind: "number" });
            }}
          >
            Use a different number
          </Button>
        </form>
      </main>
    );
  }

  return (
    <main id="main" className={styles.page} data-phone-step="number">
      <div className={styles.content}>
        <span className={styles.badge} data-tone="voice" aria-hidden="true">
          <PhoneIcon />
        </span>
        <h1 ref={heading} tabIndex={-1} className={styles.title}>
          {mode === "add" ? "Add a phone number" : "Continue with your phone"}
        </h1>
        <p className={styles.sub}>
          {mode === "add" ? "Then you can also sign in with a code we text you." : `We'll text you a ${CODE_LENGTH}-digit code. No password needed.`}
        </p>
      </div>

      <form className={styles.form} onSubmit={send} noValidate>
        <label className={styles.label} htmlFor={ids.phone}>
          Phone number
        </label>
        <input
          ref={phoneRef}
          id={ids.phone}
          className="tk-input"
          type="tel"
          name="phone"
          autoComplete="tel"
          inputMode="tel"
          spellCheck={false}
          required
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${ids.error} ${ids.phoneHint}` : ids.phoneHint}
        />
        <p id={ids.phoneHint} className={styles.fine}>
          {phoneHint(countries)}
        </p>
        {errorBanner}
        <Button type="submit" variant="primary" block className={styles.submit} disabled={busy} aria-busy={busy || undefined}>
          <PhoneIcon />
          {busy ? "Sending…" : "Send me a code"}
        </Button>
        {mode === "add" ? (
          <Link className="tk-btn tk-btn-ghost tk-btn-block" href="/settings#account">
            Back to settings
          </Link>
        ) : (
          <Button variant="ghost" block onClick={onCancel}>
            <Icon name="mail" />
            Use email instead
          </Button>
        )}
      </form>
    </main>
  );
}
