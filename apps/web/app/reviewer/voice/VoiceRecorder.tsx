"use client";

import { Button, Icon } from "@tamka/ui";
import { useEffect, useId, useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { langTag, languageName } from "@/lib/lesson/language";
import type { Recording, VoiceInfo } from "@/lib/trust/types";
import { confirmRecording, deleteRecording, uploadRecording, type RecordTarget } from "@/lib/voice/api";
import { MAX_SECONDS, MIC_MESSAGES, useRecorder } from "@/lib/voice/recorder";
import { ConsentDialog } from "./ConsentDialog";
import styles from "./voice.module.css";

export interface VoiceRecorderProps {
  /** Record the review task's item or word ... */
  taskId?: string;
  /** ... or, from the "Needs audio" queue, an item or a word directly (P2). */
  target?: RecordTarget;
  lang: string;
  /** The reviewer's dialects for this language (offered in the consent dialog). */
  dialects: string[];
  voice: VoiceInfo;
  /** Learners hear an upload straight away only if the item is verified. */
  verified: boolean;
  /** Consent given, a recording uploaded or deleted: the desk refreshes its voice status. */
  onChange?: () => void;
}

export const MESSAGES = {
  ...MIC_MESSAGES,
  earlier: "Recorded for an earlier version — confirm or re-record",
} as const;

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

/**
 * Record an item's audio in your own voice (M7-08). The first Record opens the one-time consent
 * dialog. Then: Record → Stop (or 10 s) → play your take → Upload; your uploaded recording can be
 * played and deleted. Nothing leaves the browser until you press Upload (the recording itself is
 * lib/voice/recorder.ts, shared with the learner's upload-free Speak, M7-06). Loaded on demand
 * (next/dynamic in TaskCard), so other routes never ship this code.
 *
 * A recording made for an earlier version of the item is hidden from learners (owner decision
 * 2026-11-23): it's marked "Recorded for an earlier version — confirm or re-record", and the
 * person who recorded it (or a lead, for other reviewers' clips) can confirm it still fits.
 *
 * P2: words are recorded the same way (`voice.target === "lexeme"`); a word's recording also plays
 * for the lesson items that say exactly the word. The server stores every upload as Ogg Opus.
 */
export function VoiceRecorder({ taskId, target, lang, dialects, voice, verified, onChange }: VoiceRecorderProps) {
  const id = useId();
  const where: RecordTarget = target ?? { kind: "task", id: taskId ?? "" };
  const noun = voice.target === "lexeme" ? "word" : "item";
  const [consent, setConsent] = useState(voice.consent);
  const [dialog, setDialog] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploaded, setUploaded] = useState<Recording | null>(voice.recording);
  const [earlier, setEarlier] = useState<Recording[]>(voice.earlier_version ?? []);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<string | null>(null);

  const audioRef = useRef<HTMLAudioElement | null>(null);
  const recordRef = useRef<HTMLButtonElement>(null);
  const playUploadedRef = useRef<HTMLButtonElement>(null);

  const recorder = useRecorder({
    onRecording: () => setStatus(`Recording. Read the text, then press Stop (at most ${MAX_SECONDS} seconds).`),
    onStopped: () => setStatus("Stopped. Play your take, then upload it or record again."),
  });
  const { phase, seconds, take, problem } = recorder.state;
  const { stop } = recorder;

  useEffect(() => () => audioRef.current?.pause(), []);

  const play = (url: string) => {
    try {
      audioRef.current?.pause();
      const audio = new Audio(url);
      audioRef.current = audio;
      void audio.play()?.catch(() => setError("That recording won't play in this browser."));
    } catch {
      setError("That recording won't play in this browser.");
    }
  };

  const start = async () => {
    if (!consent) {
      setDialog(true);
      return;
    }
    setError(null);
    await recorder.start();
  };

  const upload = async () => {
    if (!take || uploading) return;
    setUploading(true);
    setError(null);
    recorder.clearProblem();
    setStatus("Uploading…");
    try {
      const rec = await uploadRecording(where, take.blob, take.type);
      recorder.discard();
      setUploading(false);
      setUploaded(rec);
      setStatus(
        verified
          ? "Uploaded. Learners now hear your recording instead of the synthetic voice."
          : `Uploaded. Learners will hear your recording once this ${noun} is verified.`,
      );
      onChange?.();
      requestAnimationFrame(() => playUploadedRef.current?.focus());
    } catch (e) {
      setUploading(false);
      setStatus("");
      if (e instanceof ApiError && e.code === "consent_required") {
        setConsent(false);
        setError("Agree to the voice consent before uploading.");
        setDialog(true);
        return;
      }
      setError(failure(e));
    }
  };

  const remove = async () => {
    if (!uploaded) return;
    setError(null);
    try {
      await deleteRecording(uploaded.id);
      setUploaded(null);
      setStatus("Recording deleted. Learners hear an approved synthetic voice again, if there is one.");
      onChange?.();
      recordRef.current?.focus();
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        setUploaded(null);
        setStatus("That recording was already deleted.");
        return;
      }
      setError(failure(e));
    }
  };

  const heard = verified ? "Learners hear it again." : `Learners will hear it once this ${noun} is verified.`;

  const confirm = async (rec: Recording) => {
    setError(null);
    try {
      const fresh = await confirmRecording(rec.id);
      if (uploaded?.id === rec.id) setUploaded(fresh);
      setEarlier((list) => list.filter((r) => r.id !== rec.id));
      setStatus(`Confirmed for this version. ${heard}`);
      onChange?.();
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        if (uploaded?.id === rec.id) setUploaded(null);
        setEarlier((list) => list.filter((r) => r.id !== rec.id));
        setStatus("That recording was deleted.");
        return;
      }
      setError(failure(e));
    }
  };

  const recording = phase === "recording";
  const busy = phase === "starting" || uploading;
  const text = voice.text;

  return (
    <section className={styles.recorder} aria-labelledby={`${id}-title`} data-recorder data-phase={uploading ? "uploading" : phase}>
      <h3 id={`${id}-title`} className={styles.title}>
        Record it in your voice
      </h3>
      {text ? (
        <>
          <p className={styles.muted} id={`${id}-instructions`}>
            Read exactly this, at a natural pace:
          </p>
          <p className={styles.readText} lang={langTag(lang)}>
            {text}
          </p>
          {voice.covers ? (
            <p className={styles.muted}>
              Your recording of this word also plays in {voice.covers === 1 ? "1 lesson item that says" : `${voice.covers} lesson items that say`} exactly this.
            </p>
          ) : null}
          <div className={styles.controls}>
            <Button
              ref={recordRef}
              variant={recording ? "primary" : "quiet"}
              className={styles.recordButton}
              disabled={busy}
              aria-describedby={`${id}-instructions`}
              onClick={() => (recording ? stop() : void start())}
            >
              <Icon name={recording ? "x" : "mic"} />
              {recording ? "Stop" : take ? "Record again" : "Record"}
            </Button>
            {take && !recording ? (
              <>
                <Button disabled={busy} onClick={() => play(take.url)}>
                  <Icon name="speaker" />
                  Play your take
                </Button>
                <Button variant="primary" disabled={busy} onClick={() => void upload()}>
                  Upload
                </Button>
              </>
            ) : null}
          </div>
          {recording ? (
            <p className={styles.timer}>
              <span className={styles.dot} aria-hidden="true" />
              Recording: {seconds} of {MAX_SECONDS} seconds
            </p>
          ) : null}
        </>
      ) : (
        <p className={styles.muted}>This item has no text to read yet.</p>
      )}

      <p role="status" className={styles.status}>
        {status}
      </p>
      {error || problem ? (
        <p role="alert" className={styles.error}>
          {error ?? MESSAGES[problem!]}
        </p>
      ) : null}

      {uploaded ? (
        <div className={styles.uploaded} data-recording-id={uploaded.id} data-stale={uploaded.stale ? "" : undefined}>
          <p>
            <b>Your recording</b>
            <span className={styles.muted}>
              {" "}
              · {uploaded.created_at.slice(0, 10)}
              {uploaded.speaker ? ` · credited to ${uploaded.speaker}` : " · not credited by name"}
            </span>
          </p>
          {uploaded.stale ? (
            <p className={styles.stale}>
              <b>{MESSAGES.earlier}.</b> Learners don&apos;t hear it until you confirm it still matches the text above.
            </p>
          ) : null}
          <div className={styles.controls}>
            <Button ref={playUploadedRef} onClick={() => play(uploaded.url)}>
              <Icon name="speaker" />
              Play your recording
            </Button>
            {uploaded.stale ? (
              <Button variant="primary" onClick={() => void confirm(uploaded)}>
                Confirm it still fits
              </Button>
            ) : null}
            <Button className={styles.danger} onClick={() => void remove()}>
              Delete recording
            </Button>
          </div>
        </div>
      ) : null}

      {earlier.length > 0 ? (
        <div className={styles.uploaded} data-earlier-version>
          <p>
            <b>Other reviewers&apos; recordings: {MESSAGES.earlier.toLowerCase()}</b>
          </p>
          <p className={styles.muted}>As a lead you can confirm a recording still matches the text above; the reviewer who made it can re-record.</p>
          <ul className={styles.earlierList}>
            {earlier.map((rec, i) => (
              <li key={rec.id} data-recording-id={rec.id}>
                <span>
                  Recording {i + 1}
                  <span className={styles.muted}>
                    {" "}
                    · {rec.created_at.slice(0, 10)}
                    {rec.item_revision ? ` · for revision ${rec.item_revision}` : ""}
                    {rec.speaker ? ` · ${rec.speaker}` : ""}
                  </span>
                </span>
                <span className={styles.controls}>
                  <Button onClick={() => play(rec.url)} aria-label={`Play recording ${i + 1}`}>
                    <Icon name="speaker" />
                    Play
                  </Button>
                  <Button onClick={() => void confirm(rec)} aria-label={`Confirm recording ${i + 1} still fits`}>
                    Confirm
                  </Button>
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {dialog ? (
        <ConsentDialog
          languageName={languageName(lang)}
          dialects={dialects}
          onClose={() => setDialog(false)}
          onConsented={() => {
            setConsent(true);
            setDialog(false);
            setError(null);
            setStatus("Thank you. Press Record when you're ready.");
            onChange?.();
          }}
        />
      ) : null}
    </section>
  );
}
