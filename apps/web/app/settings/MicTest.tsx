"use client";

import { Button } from "@tamka/ui";
import { useEffect, useState } from "react";
import styles from "./settings.module.css";

type Phase = "asking" | "listening" | "heard" | "silent" | "blocked" | "unsupported";

const LISTEN_MS = 5_000;
const HEARD = 0.08;

const COPY: Record<Phase, string> = {
  asking: "Asking for your microphone…",
  listening: "Listening for 5 seconds. Say something.",
  heard: "We heard you. Your microphone works.",
  silent: "We didn't hear anything. Check that the microphone is on and not muted, then try again.",
  blocked: "Microphone is blocked. Allow it in your browser's site settings, then try again.",
  unsupported: "This browser can't use a microphone here.",
};

/**
 * "Test mic" (M8-03). Listens for five seconds and shows the input level, then releases the
 * microphone. Nothing is recorded, stored or sent: the level is read from the live stream and
 * dropped (CLAUDE.md rule 5). Loaded on the first tap.
 */
export function MicTest() {
  const [phase, setPhase] = useState<Phase>("asking");
  const [level, setLevel] = useState(0);
  const [run, setRun] = useState(0);

  useEffect(() => {
    let live = true;
    let stream: MediaStream | null = null;
    let ctx: AudioContext | null = null;
    let raf = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let peak = 0;
    const stop = () => {
      cancelAnimationFrame(raf);
      if (timer) clearTimeout(timer);
      stream?.getTracks().forEach((t) => t.stop());
      void ctx?.close().catch(() => undefined);
      stream = null;
      ctx = null;
    };
    const start = async () => {
      if (!navigator.mediaDevices?.getUserMedia || typeof AudioContext === "undefined") {
        setPhase("unsupported");
        return;
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch (e) {
        if (live) setPhase(e instanceof DOMException && (e.name === "NotAllowedError" || e.name === "SecurityError") ? "blocked" : "unsupported");
        return;
      }
      if (!live) return stop();
      ctx = new AudioContext();
      void ctx.resume().catch(() => undefined); // started from the tap, but may begin suspended
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 512;
      ctx.createMediaStreamSource(stream).connect(analyser);
      const data = new Uint8Array(analyser.fftSize);
      setPhase("listening");
      const tick = () => {
        analyser.getByteTimeDomainData(data);
        let max = 0;
        for (const v of data) max = Math.max(max, Math.abs(v - 128));
        const now = Math.min(1, max / 64);
        peak = Math.max(peak, now);
        setLevel(now);
        raf = requestAnimationFrame(tick);
      };
      tick();
      timer = setTimeout(() => {
        stop();
        setLevel(0);
        setPhase(peak > HEARD ? "heard" : "silent");
      }, LISTEN_MS);
    };
    void start();
    return () => {
      live = false;
      stop();
    };
  }, [run]);

  const done = phase !== "asking" && phase !== "listening";
  return (
    <div className={styles.mic} data-mic={phase}>
      <span className={styles.meter} aria-hidden="true">
        <span style={{ width: `${Math.round(level * 100)}%` }} />
      </span>
      <p role="status">{COPY[phase]}</p>
      {done && phase !== "unsupported" ? (
        <Button
          onClick={() => {
            setPhase("asking");
            setRun((n) => n + 1);
          }}
        >
          Test again
        </Button>
      ) : null}
    </div>
  );
}
