"use client";

import { Button, Icon } from "@tamka/ui";
import { useEffect, useId, useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { langTag, languageName } from "@/lib/lesson/language";
import type { Recording, VoiceInfo } from "@/lib/trust/types";
import { MAX_SECONDS, confirmRecording, deleteRecording, pickRecordingType, uploadRecording, type RecordTarget } from "@/lib/voice/api";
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

type Phase = "idle" | "starting" | "recording" | "recorded" | "uploading";
interface Take {
  blob: Blob;
  url: string;
  type: string;
}

export const MESSAGES = {
  unsupported: "This browser can't record audio. Try a recent Chrome, Firefox, Edge or Safari.",
  denied: "Tamka can't use your microphone. Allow microphone access for this site in your browser's settings, then press Record again.",
  noMic: "No microphone found. Connect one, then press Record again.",
  micFailed: "The microphone didn't start. Press Record to try again.",
  empty: "Nothing was recorded. Press Record to try again.",
  earlier: "Recorded for an earlier version — confirm or re-record",
} as const;

function micMessage(e: unknown): string {
  const name = e instanceof Error || (typeof e === "object" && e !== null && "name" in e) ? String((e as { name?: unknown }).name) : "";
  if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError") return MESSAGES.denied;
  if (name === "NotFoundError" || name === "OverconstrainedError" || name === "DevicesNotFoundError") return MESSAGES.noMic;
  return MESSAGES.micFailed;
}

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

/**
 * Record an item's audio in your own voice (M7-08). The first Record opens the one-time consent
 * dialog. Then: Record → Stop (or 10 s) → play your take → Upload; your uploaded recording can be
 * played and deleted. Nothing leaves the browser until you press Upload. Loaded on demand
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
  const [phase, setPhase] = useState<Phase>("idle");
  const [take, setTake] = useState<Take | null>(null);
  const [uploaded, setUploaded] = useState<Recording | null>(voice.recording);
  const [earlier, setEarlier] = useState<Recording[]>(voice.earlier_version ?? []);
  const [seconds, setSeconds] = useState(0);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<string | null>(null);

  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const timersRef = useRef<Array<ReturnType<typeof setTimeout>>>([]);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const takeUrlRef = useRef<string | null>(null);
  const recordRef = useRef<HTMLButtonElement>(null);
  const playUploadedRef = useRef<HTMLButtonElement>(null);

  const clearTimers = () => {
    for (const t of timersRef.current) clearTimeout(t);
    timersRef.current = [];
  };
  const stopStream = () => {
    for (const track of streamRef.current?.getTracks() ?? []) track.stop();
    streamRef.current = null;
  };

  useEffect(
    () => () => {
      clearTimers();
      const rec = recorderRef.current;
      if (rec && rec.state !== "inactive") {
        rec.onstop = null;
        rec.stop();
      }
      stopStream();
      if (takeUrlRef.current) URL.revokeObjectURL(takeUrlRef.current);
      audioRef.current?.pause();
    },
    [],
  );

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

  const stop = () => {
    const rec = recorderRef.current;
    if (rec && rec.state !== "inactive") rec.stop();
  };

  const start = async () => {
    if (!consent) {
      setDialog(true);
      return;
    }
    setError(null);
    const media = typeof navigator === "undefined" ? undefined : navigator.mediaDevices;
    if (!media?.getUserMedia || typeof MediaRecorder === "undefined") {
      setError(MESSAGES.unsupported);
      return;
    }
    setPhase("starting");
    let stream: MediaStream;
    try {
      stream = await media.getUserMedia({ audio: true });
    } catch (e) {
      setPhase(take ? "recorded" : "idle");
      setError(micMessage(e));
      return;
    }
    streamRef.current = stream;
    const wanted = pickRecordingType((t) => (typeof MediaRecorder.isTypeSupported === "function" ? MediaRecorder.isTypeSupported(t) : false));
    let rec: MediaRecorder;
    try {
      rec = wanted ? new MediaRecorder(stream, { mimeType: wanted }) : new MediaRecorder(stream);
    } catch {
      stopStream();
      setPhase(take ? "recorded" : "idle");
      setError(MESSAGES.unsupported);
      return;
    }
    const chunks: Blob[] = [];
    rec.ondataavailable = (e: BlobEvent) => {
      if (e.data && e.data.size > 0) chunks.push(e.data);
    };
    rec.onstop = () => {
      clearTimers();
      stopStream();
      recorderRef.current = null;
      const type = rec.mimeType || wanted || "audio/webm";
      const blob = new Blob(chunks, { type });
      if (blob.size === 0) {
        setPhase(take ? "recorded" : "idle");
        setError(MESSAGES.empty);
        return;
      }
      if (takeUrlRef.current) URL.revokeObjectURL(takeUrlRef.current);
      const url = URL.createObjectURL(blob);
      takeUrlRef.current = url;
      setTake({ blob, url, type });
      setPhase("recorded");
      setStatus("Stopped. Play your take, then upload it or record again.");
    };
    recorderRef.current = rec;
    rec.start();
    setSeconds(0);
    setPhase("recording");
    setStatus(`Recording. Read the text, then press Stop (at most ${MAX_SECONDS} seconds).`);
    for (let s = 1; s <= MAX_SECONDS; s++) {
      timersRef.current.push(setTimeout(() => (s === MAX_SECONDS ? stop() : setSeconds(s)), s * 1000));
    }
  };

  const upload = async () => {
    if (!take || phase === "uploading") return;
    setPhase("uploading");
    setError(null);
    setStatus("Uploading…");
    try {
      const rec = await uploadRecording(where, take.blob, take.type);
      URL.revokeObjectURL(take.url);
      takeUrlRef.current = null;
      setTake(null);
      setUploaded(rec);
      setPhase("idle");
      setStatus(
        verified
          ? "Uploaded. Learners now hear your recording instead of the synthetic voice."
          : `Uploaded. Learners will hear your recording once this ${noun} is verified.`,
      );
      onChange?.();
      requestAnimationFrame(() => playUploadedRef.current?.focus());
    } catch (e) {
      setPhase("recorded");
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
  const busy = phase === "starting" || phase === "uploading";
  const text = voice.text;

  return (
    <section className={styles.recorder} aria-labelledby={`${id}-title`} data-recorder data-phase={phase}>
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
      {error ? (
        <p role="alert" className={styles.error}>
          {error}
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
