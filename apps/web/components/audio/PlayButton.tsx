"use client";

import { Icon, IconButton, type AudioSource } from "@tamka/ui";
import { useEffect, useId, useSyncExternalStore } from "react";

/**
 * One <audio> for the whole page (landing, /learn, /lexicon, word pages): starting a clip stops
 * the one before, and every PlayButton knows whether it's the one playing. A second tap restarts.
 */
let audio: HTMLAudioElement | null = null;
let playingKey: string | null = null;
const listeners = new Set<() => void>();

function setPlaying(key: string | null): void {
  if (playingKey === key) return;
  playingKey = key;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function element(): HTMLAudioElement {
  if (!audio) {
    audio = new Audio();
    const stop = () => setPlaying(null);
    for (const type of ["ended", "pause", "error"]) audio.addEventListener?.(type, stop);
  }
  return audio;
}

/** Plays `url` for the button `key`. Exported for tests. */
export function playClip(key: string, url: string): void {
  try {
    const el = element();
    if (el.src !== url) el.src = url;
    el.currentTime = 0;
    const started = el.play();
    if (started && typeof started.then === "function") {
      started.then(() => setPlaying(key)).catch(() => setPlaying(null));
    } else {
      setPlaying(key);
    }
  } catch {
    // Autoplay policy or an unsupported clip: nothing plays, nothing to show.
    setPlaying(null);
  }
}

export interface PlayButtonProps {
  /** Signed clip URL; without one the honest "No audio yet" state shows instead of a button. */
  url?: string | null;
  /** What the clip says (the button's name: "Play <text>"). */
  text: string;
  source?: AudioSource;
  className?: string;
}

/**
 * A speaker button with the waveform while its clip plays (design pass item 4), or a muted
 * "No audio yet" note when there's no clip (item 9). The waveform is decorative; the button's
 * name and a polite live region say "Playing …" for screen readers.
 */
export function PlayButton({ url, text, source, className }: PlayButtonProps) {
  const key = useId();
  const playing = useSyncExternalStore(
    subscribe,
    () => playingKey === key,
    () => false,
  );
  // Leaving the page (or the card) stops its clip, so no other button inherits "Playing".
  useEffect(
    () => () => {
      if (playingKey === key) {
        audio?.pause();
        setPlaying(null);
      }
    },
    [key],
  );
  if (!url) {
    return (
      <span className={`tk-no-audio ${className ?? ""}`} data-no-audio>
        <Icon name="speaker" />
        No audio yet
      </span>
    );
  }
  return (
    <span className={className} data-audio>
      {/* SpeakerButton's look and name ("Play <text>"; synthetic voices say so), plus the playing state. */}
      <IconButton
        icon="speaker"
        label={`${playing ? "Playing" : "Play"} ${text}${source === "synthetic" ? " (synthetic voice)" : ""}`}
        className={playing ? "is-playing" : undefined}
        onClick={() => playClip(key, url)}
      />
      <span className="visually-hidden" aria-live="polite">
        {playing ? `Playing ${text}` : ""}
      </span>
    </span>
  );
}
