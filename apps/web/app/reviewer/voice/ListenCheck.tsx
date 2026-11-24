"use client";

import { Button, Icon } from "@tamka/ui";
import { useEffect, useId, useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { langTag } from "@/lib/lesson/language";
import type { ListenClip } from "@/lib/trust/types";
import { NOTE_MAX, listenCheck, type Verdict } from "@/lib/voice/api";
import styles from "./voice.module.css";

export interface ListenCheckProps {
  clip: ListenClip;
  /** What the clip should say (the word or the item's audio text). */
  text: string | null;
  lang: string;
  /** A check was saved (the queue refreshes its counts). */
  onChange?: (clip: ListenClip) => void;
}

export const LISTEN_MESSAGES = {
  approved: "Thank you. Learners now hear this synthetic voice, labelled “Synthetic voice”, until someone records it natively.",
  rejected: "Thank you. Learners won't hear this clip. It stays in “Needs audio” for a native recording.",
} as const;

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

const STATUS_TEXT: Record<ListenClip["status"], string> = {
  pending: "Waiting for a listen check: learners don't hear it yet.",
  approved: "Approved: learners hear it (labelled “Synthetic voice”) until there's a native recording.",
  rejected: "Rejected: learners don't hear it.",
};

/**
 * The listen check for a synthetic draft (P2, owner 2026-11-24): play it, then "Sounds right" or
 * "Doesn't sound right" (with an optional note). One "Sounds right" from a reviewer of the
 * language makes it servable; "Doesn't sound right" takes it out. Every check is stored as a human
 * audio rating. Reviewer routes only (loaded with the recorder).
 */
export function ListenCheck({ clip: initial, text, lang, onChange }: ListenCheckProps) {
  const id = useId();
  const [clip, setClip] = useState(initial);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  useEffect(() => () => audioRef.current?.pause(), []);

  const play = () => {
    try {
      audioRef.current?.pause();
      const audio = new Audio(clip.url);
      audioRef.current = audio;
      void audio.play()?.catch(() => setError("That clip won't play in this browser."));
    } catch {
      setError("That clip won't play in this browser.");
    }
  };

  const send = async (verdict: Verdict) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const fresh = await listenCheck(clip.id, verdict, note);
      setClip(fresh);
      setNote("");
      setStatus(fresh.status === "rejected" ? LISTEN_MESSAGES.rejected : LISTEN_MESSAGES.approved);
      onChange?.(fresh);
    } catch (e) {
      setError(failure(e));
    } finally {
      setBusy(false);
    }
  };

  const open = clip.status !== "rejected";

  return (
    <section className={styles.recorder} aria-labelledby={`${id}-title`} data-listen-check={clip.status} data-clip-id={clip.id}>
      <h3 id={`${id}-title`} className={styles.title}>
        Listen check: synthetic voice
      </h3>
      <p className={styles.muted}>
        {text ? (
          <>
            It should say <b lang={langTag(lang)}>{text}</b>.{" "}
          </>
        ) : null}
        Does it sound like a {lang === "kln-nandi" ? "Nandi" : "native"} speaker saying it? Voice: {clip.speaker ?? "synthetic"}.
      </p>
      <p className={styles.listenState}>{STATUS_TEXT[clip.status]}</p>
      <div className={styles.controls}>
        <Button onClick={play}>
          <Icon name="speaker" />
          Play the synthetic clip
        </Button>
      </div>
      {open ? (
        <>
          <div className={styles.field}>
            <label className={styles.label} htmlFor={`${id}-note`}>
              Note (optional)
            </label>
            <input
              id={`${id}-note`}
              className="tk-input"
              value={note}
              maxLength={NOTE_MAX}
              placeholder="e.g. wrong stress, too fast"
              onChange={(e) => setNote(e.target.value)}
            />
          </div>
          <div className={styles.controls}>
            {clip.status === "pending" ? (
              <Button variant="primary" disabled={busy} onClick={() => void send("sounds_right")}>
                Sounds right
              </Button>
            ) : null}
            <Button className={styles.danger} disabled={busy} onClick={() => void send("doesnt_sound_right")}>
              Doesn&apos;t sound right
            </Button>
          </div>
        </>
      ) : null}
      <p className={styles.muted}>
        Checks so far: {clip.sounds_right} sounds right, {clip.doesnt_sound_right} doesn&apos;t.
      </p>
      <p role="status" className={styles.status}>
        {status}
      </p>
      {error ? (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      ) : null}
    </section>
  );
}
