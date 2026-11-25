"use client";

import { Banner, Button, Icon } from "@tamka/ui";
import Link from "next/link";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { looksLikeEmail } from "@/lib/auth";
import type { Language } from "@/lib/languages";
import {
  DIALECT_MAX,
  NOTE_MAX,
  PRIVACY_NOTE,
  PROFICIENCY_OPTIONS,
  consentLabel,
  dialectHint,
  interestErrorMessage,
  interestPayload,
  learningDecline,
  submitInterest,
  type Proficiency,
} from "@/lib/reviewers";
import styles from "./join.module.css";

type Phase = { kind: "form"; error: string | null; sending: boolean } | { kind: "sent"; lang: string };

/**
 * The reviewer interest form (P7): email, language, how well they speak it, an optional dialect or
 * area, "I can record audio", an optional note and consent. Learners are thanked and declined
 * politely in the form; only native and fluent speakers are sent to the API.
 */
export function JoinForm({ languages, initialLang }: { languages: Language[]; initialLang: string }) {
  const [email, setEmail] = useState("");
  const [lang, setLang] = useState(initialLang);
  const [proficiency, setProficiency] = useState<Proficiency | null>(null);
  const [dialect, setDialect] = useState("");
  const [canRecord, setCanRecord] = useState(false);
  const [note, setNote] = useState("");
  const [consent, setConsent] = useState(false);
  const [website, setWebsite] = useState("");
  const [phase, setPhase] = useState<Phase>({ kind: "form", error: null, sending: false });
  const emailRef = useRef<HTMLInputElement>(null);
  const firstLevelRef = useRef<HTMLInputElement>(null);
  const sentHeading = useRef<HTMLHeadingElement>(null);
  const errorId = useId();
  const privacyId = useId();
  const dialectHintId = useId();
  const learningId = useId();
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
          <p className={styles.fine}>A lead reviewer reads every offer. If they invite you, you&apos;ll get a link that signs you in to the reviewer desk.</p>
        </div>
        <div className={styles.actions}>
          <Link className="tk-btn tk-btn-primary tk-btn-block" href="/">
            Back to Tamka
          </Link>
        </div>
      </main>
    );
  }

  /** The first problem with the form, and where to put focus; null when it can be sent. */
  const problem = (): { error: string; focus?: HTMLElement | null } | null => {
    if (!looksLikeEmail(email.normalize("NFC").trim())) return { error: "Enter an email address, like name@example.com.", focus: emailRef.current };
    if (proficiency === null) return { error: `Choose how well you speak ${nameOf(lang)}.`, focus: firstLevelRef.current };
    if (proficiency === "learning") return { error: learningDecline(nameOf(lang)) };
    if (!consent) return { error: "Tick the box so we may email you about reviewing." };
    return null;
  };

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (phase.sending) return;
    const wrong = problem();
    if (wrong || proficiency === null || proficiency === "learning") {
      setPhase({ kind: "form", error: wrong?.error ?? null, sending: false });
      wrong?.focus?.focus();
      return;
    }
    const body = interestPayload({ email, lang, proficiency, dialect, note, canRecord, consent, website });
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

        <fieldset className={styles.fieldset} aria-describedby={proficiency === "learning" ? learningId : undefined}>
          <legend className={styles.label}>How well do you speak {nameOf(lang)}?</legend>
          {PROFICIENCY_OPTIONS.map((o, i) => (
            <label key={o.value} className={styles.check} htmlFor={`join-level-${o.value}`}>
              <input
                ref={i === 0 ? firstLevelRef : undefined}
                id={`join-level-${o.value}`}
                type="radio"
                name="proficiency"
                value={o.value}
                required
                checked={proficiency === o.value}
                onChange={() => setProficiency(o.value)}
              />
              <span>{o.label}</span>
            </label>
          ))}
          <div aria-live="polite">
            {proficiency === "learning" ? (
              <p id={learningId} className={styles.notice}>
                {learningDecline(nameOf(lang))}
              </p>
            ) : null}
          </div>
        </fieldset>

        <label className={styles.label} htmlFor="join-dialect">
          Dialect or area <span className={styles.optional}>(optional)</span>
        </label>
        <input
          id="join-dialect"
          className="tk-input"
          type="text"
          name="dialect"
          autoComplete="off"
          maxLength={DIALECT_MAX}
          value={dialect}
          onChange={(e) => setDialect(e.target.value)}
          aria-describedby={dialectHintId}
        />
        <p id={dialectHintId} className={styles.fine}>
          {dialectHint(lang)}
        </p>

        <label className={styles.check} htmlFor="join-record">
          <input id="join-record" type="checkbox" name="can_record" checked={canRecord} onChange={(e) => setCanRecord(e.target.checked)} />
          <span>
            I can record audio of words and short sentences <span className={styles.optional}>(optional)</span>
          </span>
        </label>

        <label className={styles.label} htmlFor="join-note">
          Anything else we should know? <span className={styles.optional}>(optional)</span>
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

        {/* Honeypot: hidden from people and screen readers, so only bots fill it in. */}
        <div className={styles.trap} aria-hidden="true">
          <label htmlFor="join-website">Leave this empty</label>
          <input id="join-website" type="text" name="website" tabIndex={-1} autoComplete="off" value={website} onChange={(e) => setWebsite(e.target.value)} />
        </div>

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
