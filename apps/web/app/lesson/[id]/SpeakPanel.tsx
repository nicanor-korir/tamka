"use client";

/**
 * M7-06 Speak (self-compare): record yourself saying the item, then play your take and the clip
 * side by side. Not graded and never sent anywhere: the take is a Blob behind an object URL in
 * memory (lib/voice/recorder.ts), gone when the item changes. No attempt, no upload, no storage
 * (CLAUDE.md rule 5). Loaded on the first tap of "Speak" (M7-02 JS budget).
 */
import { Button, Icon, cx } from "@tamka/ui";
import { useEffect, useId, useRef, useState } from "react";
import { MAX_SECONDS, MIC_MESSAGES, useRecorder } from "@/lib/voice/recorder";
import styles from "./speak.module.css";

export const SPEAK_COPY = {
  privacy: "Your recording stays on this device. Tamka never uploads or keeps it.",
  recording: `Recording… Say it, then press Stop (${MAX_SECONDS} seconds at most).`,
  stopped: "Stopped. Play your take, then the clip, to compare.",
  starting: "Waiting for the microphone…",
  blockedTitle: "Microphone is blocked",
  carryOn: "You can carry on with the lesson without it.",
} as const;

type Playing = "take" | "clip" | null;

export interface SpeakPanelProps {
  /** The item's approved clip (native recording or approved synthetic voice). */
  clipUrl: string;
  source?: "native" | "synthetic";
}

export function SpeakPanel({ clipUrl, source }: SpeakPanelProps) {
  const id = useId();
  const [status, setStatus] = useState("");
  const [playing, setPlaying] = useState<Playing>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const recordRef = useRef<HTMLButtonElement>(null);
  const takeRef = useRef<HTMLButtonElement>(null);
  const recorder = useRecorder({
    onRecording: () => setStatus(SPEAK_COPY.recording),
    onStopped: () => setStatus(SPEAK_COPY.stopped),
  });
  const { phase, seconds, take, problem } = recorder.state;
  const recording = phase === "recording";

  // A new take: focus moves to "Play your take" once it's rendered (the recorder's stop event
  // isn't a React event, so its update commits after the next frame).
  useEffect(() => {
    if (take) takeRef.current?.focus();
  }, [take]);

  // Opened by a deliberate tap: focus goes to Record. Leaving the item stops any playback.
  useEffect(() => {
    recordRef.current?.focus();
    return () => {
      const audio = audioRef.current;
      if (audio) {
        audio.onpause = null;
        audio.pause();
      }
    };
  }, []);

  const play = (which: Exclude<Playing, null>, url: string) => {
    try {
      const audio = (audioRef.current ??= new Audio());
      audio.onplaying = () => setPlaying(which);
      audio.onpause = audio.onended = audio.onerror = () => setPlaying(null);
      if (audio.src !== url) audio.src = url;
      audio.currentTime = 0;
      void audio.play()?.catch(() => setPlaying(null));
    } catch {
      setPlaying(null);
    }
  };

  const toggle = () => {
    if (phase === "starting") return;
    if (recording) {
      recorder.stop();
      return;
    }
    // Don't record the clip through the speakers.
    audioRef.current?.pause();
    setStatus(SPEAK_COPY.starting);
    void recorder.start().then(() => setStatus((s) => (s === SPEAK_COPY.starting ? "" : s)));
  };

  const unsupported = problem === "unsupported";
  const label = recording ? "Stop" : take ? "Record again" : "Record";
  const clipLabel = source === "synthetic" ? "Play the clip (synthetic voice)" : source === "native" ? "Play the native clip" : "Play the clip";

  return (
    <section className={styles.panel} aria-labelledby={`${id}-title`} data-speak data-phase={phase}>
      <h2 id={`${id}-title`} className={styles.title}>
        Say it yourself
      </h2>
      <p className={styles.muted}>Record yourself, then play your take and the clip to compare. Not graded.</p>

      {unsupported ? null : (
        <div className={styles.orbRow}>
          <button
            ref={recordRef}
            type="button"
            className={cx("tk-orb", styles.orb, recording && styles.isRecording)}
            aria-label={label}
            aria-describedby={`${id}-timer`}
            // Not `disabled`: a disabled button drops keyboard focus, and Stop must keep it.
            aria-disabled={phase === "starting" || undefined}
            onClick={toggle}
          >
            {recording ? (
              <span className="eq" aria-hidden="true">
                <i />
                <i />
                <i />
                <i />
              </span>
            ) : (
              <Icon name="mic" />
            )}
          </button>
          <span className={styles.orbLabel} aria-hidden="true">
            {label}
          </span>
          <span id={`${id}-timer`} className={styles.timer}>
            {recording ? `Recording: ${seconds} of ${MAX_SECONDS} seconds` : ""}
          </span>
        </div>
      )}

      <div className={styles.compare} role="group" aria-label="Compare">
        {take && !recording ? (
          <Button ref={takeRef} className={cx(playing === "take" && styles.isPlaying)} onClick={() => play("take", take.url)}>
            <Icon name="speaker" />
            Play your take
          </Button>
        ) : null}
        <Button className={cx(playing === "clip" && styles.isPlaying)} disabled={recording || phase === "starting"} onClick={() => play("clip", clipUrl)}>
          <Icon name="speaker" />
          {clipLabel}
        </Button>
      </div>

      <p role="status" className={styles.status}>
        {status}
      </p>
      {problem ? (
        <div role="alert" className={styles.problem} data-mic-problem={problem}>
          {problem === "denied" ? (
            <p className={styles.problemTitle}>
              <Icon name="error" />
              {SPEAK_COPY.blockedTitle}
            </p>
          ) : null}
          <p>
            {MIC_MESSAGES[problem]} {SPEAK_COPY.carryOn}
          </p>
        </div>
      ) : null}

      <p className={styles.privacy}>
        <Icon name="lock" />
        {SPEAK_COPY.privacy}
      </p>
    </section>
  );
}
