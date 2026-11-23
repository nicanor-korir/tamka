"use client";

import { Banner, Button, Icon } from "@tamka/ui";
import Link from "next/link";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { looksLikeEmail } from "@/lib/auth";
import type { Language } from "@/lib/languages";
import { NOTE_MAX, PRIVACY_NOTE, consentLabel, interestErrorMessage, interestPayload, submitInterest } from "@/lib/reviewers";
import styles from "./join.module.css";

type Phase = { kind: "form"; error: string | null; sending: boolean } | { kind: "sent"; lang: string };

/** The reviewer interest form: email (required), language, an optional note and consent. */
export function JoinForm({ languages, initialLang }: { languages: Language[]; initialLang: string }) {
  const [email, setEmail] = useState("");
  const [lang, setLang] = useState(initialLang);
  const [note, setNote] = useState("");
  const [consent, setConsent] = useState(false);
  const [phase, setPhase] = useState<Phase>({ kind: "form", error: null, sending: false });
  const emailRef = useRef<HTMLInputElement>(null);
  const sentHeading = useRef<HTMLHeadingElement>(null);
  const errorId = useId();
  const privacyId = useId();
  const nameOf = (code: string) => languages.find((l) => l.code === code)?.name ?? code;

  useEffect(() => {
    if (phase.kind === "sent") sentHeading.current?.focus();
  }, [phase.kind]);

  if (phase.kind === "sent") {
    return (
      <main id="main" className={styles.page}>
        <div className={styles.content}>
          <span className={styles.badge} aria-hidden="true">
            <Icon name="success" />
          </span>
          <h1 ref={sentHeading} tabIndex={-1} className={styles.title}>
            Thank you!
          </h1>
          <p className={styles.sub} role="status">
            We&apos;ll email you about reviewing {nameOf(phase.lang)}.
          </p>
        </div>
        <div className={styles.actions}>
          <Link className="tk-btn tk-btn-primary tk-btn-block" href="/">
            Back to Tamka
          </Link>
        </div>
      </main>
    );
  }

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (phase.sending) return;
    const body = interestPayload({ email, lang, note, consent });
    if (!looksLikeEmail(body.email)) {
      setPhase({ kind: "form", error: "Enter an email address, like name@example.com.", sending: false });
      emailRef.current?.focus();
      return;
    }
    if (!consent) {
      setPhase({ kind: "form", error: "Tick the box so we may email you about reviewing.", sending: false });
      return;
    }
    setPhase({ kind: "form", error: null, sending: true });
    try {
      await submitInterest(body);
      setPhase({ kind: "sent", lang });
    } catch (error) {
      setPhase({ kind: "form", error: interestErrorMessage(error), sending: false });
    }
  };

  const describedBy = phase.error ? `${errorId} ${privacyId}` : privacyId;

  return (
    <main id="main" className={styles.page}>
      <div className={styles.content}>
        <span className={styles.badge} aria-hidden="true">
          <Icon name="user" />
        </span>
        <h1 className={styles.title}>Help us build {nameOf(lang)}</h1>
        <p className={styles.sub}>
          Tamka only teaches what native speakers have checked. Review a few sentences a day from your phone, and we&apos;ll tell you how it works.
        </p>
      </div>

      <form className={styles.form} onSubmit={submit} noValidate>
        <label className={styles.label} htmlFor="join-email">
          Email
        </label>
        <input
          ref={emailRef}
          id="join-email"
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
          aria-describedby={describedBy}
        />

        <label className={styles.label} htmlFor="join-lang">
          Language
        </label>
        <select id="join-lang" className={`tk-input ${styles.select}`} name="lang" value={lang} onChange={(e) => setLang(e.target.value)}>
          {languages.map((l) => (
            <option key={l.code} value={l.code}>
              {l.name}
            </option>
          ))}
        </select>

        <label className={styles.label} htmlFor="join-note">
          Which dialect, or where you&apos;re from <span className={styles.optional}>(optional)</span>
        </label>
        <textarea
          id="join-note"
          className={`tk-input ${styles.textarea}`}
          name="note"
          rows={3}
          maxLength={NOTE_MAX}
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />

        <label className={styles.check} htmlFor="join-consent">
          <input id="join-consent" type="checkbox" name="consent" required checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          <span>{consentLabel(nameOf(lang))}</span>
        </label>
        <p id={privacyId} className={styles.fine}>
          {PRIVACY_NOTE}
        </p>

        <div aria-live="polite">
          {phase.error ? (
            <div id={errorId}>
              <Banner tone="error">{phase.error}</Banner>
            </div>
          ) : null}
        </div>
        <Button type="submit" variant="primary" block className={styles.submit} disabled={phase.sending} aria-busy={phase.sending || undefined}>
          {phase.sending ? "Sending…" : "Send"}
        </Button>
      </form>
    </main>
  );
}
