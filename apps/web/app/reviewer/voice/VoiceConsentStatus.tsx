"use client";

import { Button } from "@tamka/ui";
import { useEffect, useId, useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import type { ConsentStatus } from "@/lib/trust/types";
import { getVoiceConsent, withdrawVoiceConsent } from "@/lib/voice/api";
import styles from "./voice.module.css";

export interface VoiceConsentStatusProps {
  /** From GET /reviewer/voice-consent (server-rendered). */
  initial: ConsentStatus;
  /** Bumped when the recorder changes something: the status is fetched again. */
  refreshKey?: number;
  /** After a withdrawal, so the open task card can drop its recording. */
  onWithdrawn?: () => void;
}

const plural = (n: number) => (n === 1 ? "1 recording" : `${n} recordings`);

/**
 * "Your voice" in the desk sidebar (M7-08): your consent and how many recordings you have, and
 * "Withdraw voice consent", which asks once more and then deletes every recording you made.
 */
export function VoiceConsentStatus({ initial, refreshKey = 0, onWithdrawn }: VoiceConsentStatusProps) {
  const id = useId();
  const [status, setStatus] = useState(initial);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<string | null>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const withdrawRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (refreshKey === 0) return;
    let live = true;
    getVoiceConsent()
      .then((s) => live && setStatus(s))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [refreshKey]);

  useEffect(() => {
    if (confirming) confirmRef.current?.focus();
  }, [confirming]);

  const withdraw = async () => {
    setBusy(true);
    setError(null);
    try {
      const out = await withdrawVoiceConsent();
      setStatus({ consent: null, recordings: 0 });
      setConfirming(false);
      setMessage(`Consent withdrawn. ${out.deleted_recordings === 0 ? "You had no recordings." : `${plural(out.deleted_recordings)} deleted.`}`);
      onWithdrawn?.();
    } catch (e) {
      setError(e instanceof ApiError && e.status < 500 ? e.message : "We couldn't withdraw your consent. Check your connection and try again.");
    } finally {
      setBusy(false);
    }
  };

  const { consent, recordings } = status;
  return (
    <section className={styles.consentStatus} aria-labelledby={`${id}-title`} data-voice-consent={consent ? "given" : "none"}>
      <h3 id={`${id}-title`} className={styles.title}>
        Your voice
      </h3>
      {consent ? (
        <p>
          You agreed to record on {consent.created_at.slice(0, 10)}. {plural(recordings)} in Tamka.
        </p>
      ) : (
        <p className={styles.muted}>You haven&apos;t agreed to record. Record on an item with audio asks you first.</p>
      )}
      {(consent || recordings > 0) && !confirming ? (
        <Button ref={withdrawRef} className={styles.danger} onClick={() => setConfirming(true)}>
          Withdraw voice consent
        </Button>
      ) : null}
      {confirming ? (
        <div role="group" aria-labelledby={`${id}-confirm`} className={styles.consentStatus}>
          <p id={`${id}-confirm`}>
            This deletes {recordings === 0 ? "your consent" : `all ${plural(recordings)}`} from Tamka and stops new recordings until you agree again.
            Dataset versions already released can&apos;t be recalled.
          </p>
          <Button ref={confirmRef} className={styles.danger} disabled={busy} onClick={() => void withdraw()}>
            Yes, withdraw and delete
          </Button>
          <Button
            variant="ghost"
            disabled={busy}
            onClick={() => {
              setConfirming(false);
              requestAnimationFrame(() => withdrawRef.current?.focus());
            }}
          >
            Cancel
          </Button>
        </div>
      ) : null}
      <p role="status" className={styles.status}>
        {message}
      </p>
      {error ? (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      ) : null}
    </section>
  );
}
