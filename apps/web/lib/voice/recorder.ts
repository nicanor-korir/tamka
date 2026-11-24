/**
 * Recording in the browser, with no network at all: the shared core of the reviewer recorder
 * (M7-08, which uploads a take only when the reviewer presses Upload) and the learner's Speak
 * self-compare (M7-06, which never uploads: CLAUDE.md rule 5).
 *
 * A take lives in memory only: a Blob and an object URL, revoked when it's replaced, discarded or
 * the component unmounts. Nothing goes to localStorage or IndexedDB. The microphone is released
 * (every track stopped) the moment recording stops, so the browser's mic indicator goes out.
 *
 * Imported only by lazily loaded components, so the lesson route's first load never ships it.
 */
import { useCallback, useEffect, useReducer, useRef } from "react";

/** What MediaRecorder should produce, in the server's order of preference (Safari only has mp4). */
export const RECORDING_TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"] as const;

export function pickRecordingType(isSupported: (type: string) => boolean): string | undefined {
  return RECORDING_TYPES.find((t) => {
    try {
      return isSupported(t);
    } catch {
      return false;
    }
  });
}

/** The longest take, in seconds; recording stops by itself then. */
export const MAX_SECONDS = 10;

export const MIC_MESSAGES = {
  unsupported: "This browser can't record audio. Try a recent Chrome, Firefox, Edge or Safari.",
  denied: "Tamka can't use your microphone. Allow microphone access for this site in your browser's settings, then press Record again.",
  noMic: "No microphone found. Connect one, then press Record again.",
  micFailed: "The microphone didn't start. Press Record to try again.",
  empty: "Nothing was recorded. Press Record to try again.",
} as const;

export type MicProblem = keyof typeof MIC_MESSAGES;

/** Which problem a getUserMedia rejection is. */
export function micProblem(e: unknown): MicProblem {
  const name = typeof e === "object" && e !== null && "name" in e ? String((e as { name?: unknown }).name) : "";
  if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError") return "denied";
  if (name === "NotFoundError" || name === "OverconstrainedError" || name === "DevicesNotFoundError") return "noMic";
  return "micFailed";
}

/** Whether this browser can record at all (getUserMedia and MediaRecorder). */
export function canRecord(): boolean {
  return typeof navigator !== "undefined" && typeof navigator.mediaDevices?.getUserMedia === "function" && typeof MediaRecorder !== "undefined";
}

export interface Take {
  blob: Blob;
  /** An object URL for the blob: in memory, never sent anywhere. */
  url: string;
  type: string;
}

export type RecorderPhase = "idle" | "starting" | "recording" | "recorded";

export interface RecorderState {
  phase: RecorderPhase;
  /** Whole seconds recorded so far (while recording). */
  seconds: number;
  take: Take | null;
  problem: MicProblem | null;
}

export type RecorderEvent =
  | { type: "start" }
  | { type: "recording" }
  | { type: "tick"; seconds: number }
  | { type: "stopped"; take: Take }
  | { type: "failed"; problem: MicProblem }
  | { type: "discard" }
  | { type: "clearProblem" };

export const initialRecorderState: RecorderState = { phase: "idle", seconds: 0, take: null, problem: null };

/** The recorder's state machine: idle → starting → recording → recorded (→ starting again). */
export function recorderReducer(state: RecorderState, event: RecorderEvent): RecorderState {
  switch (event.type) {
    case "start":
      return state.phase === "starting" || state.phase === "recording" ? state : { ...state, phase: "starting", problem: null };
    case "recording":
      return state.phase === "starting" ? { ...state, phase: "recording", seconds: 0 } : state;
    case "tick":
      return state.phase === "recording" ? { ...state, seconds: event.seconds } : state;
    case "stopped":
      return { ...state, phase: "recorded", seconds: 0, take: event.take, problem: null };
    case "failed":
      // An earlier take survives a failed re-record.
      return { ...state, phase: state.take ? "recorded" : "idle", seconds: 0, problem: event.problem };
    case "discard":
      return state.phase === "recording" || state.phase === "starting" ? state : { ...state, phase: "idle", take: null };
    case "clearProblem":
      return state.problem ? { ...state, problem: null } : state;
  }
}

export interface UseRecorderOptions {
  maxSeconds?: number;
  /** Recording began (the mic is live). */
  onRecording?: () => void;
  /** Recording stopped with a take. */
  onStopped?: (take: Take) => void;
}

export interface Recorder {
  state: RecorderState;
  /** Asks for the microphone and starts recording (a no-op while already starting or recording). */
  start: () => Promise<void>;
  /** Stops recording; the take arrives through state (and onStopped). */
  stop: () => void;
  /** Forgets the take and revokes its URL. */
  discard: () => void;
  clearProblem: () => void;
}

/** Record → stop (or `maxSeconds`) → a take in memory. Upload-free: what to do with the take is the caller's business. */
export function useRecorder({ maxSeconds = MAX_SECONDS, onRecording, onStopped }: UseRecorderOptions = {}): Recorder {
  const [state, dispatch] = useReducer(recorderReducer, initialRecorderState);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const timersRef = useRef<Array<ReturnType<typeof setTimeout>>>([]);
  const takeUrlRef = useRef<string | null>(null);
  const busyRef = useRef(false);
  const callbacks = useRef({ onRecording, onStopped });
  useEffect(() => {
    callbacks.current = { onRecording, onStopped };
  });

  const clearTimers = () => {
    for (const t of timersRef.current) clearTimeout(t);
    timersRef.current = [];
  };
  const releaseMic = () => {
    for (const track of streamRef.current?.getTracks() ?? []) track.stop();
    streamRef.current = null;
  };
  const revoke = () => {
    if (takeUrlRef.current) URL.revokeObjectURL(takeUrlRef.current);
    takeUrlRef.current = null;
  };

  // Unmount (e.g. the next lesson item): stop recording, release the mic, forget the take.
  useEffect(
    () => () => {
      clearTimers();
      const rec = recorderRef.current;
      recorderRef.current = null;
      if (rec && rec.state !== "inactive") {
        rec.onstop = null;
        rec.ondataavailable = null;
        try {
          rec.stop();
        } catch {
          // already stopped
        }
      }
      releaseMic();
      revoke();
      busyRef.current = false;
    },
    [],
  );

  const stop = useCallback(() => {
    const rec = recorderRef.current;
    if (rec && rec.state !== "inactive") rec.stop();
  }, []);

  const start = useCallback(async () => {
    if (busyRef.current) return;
    if (!canRecord()) {
      dispatch({ type: "failed", problem: "unsupported" });
      return;
    }
    busyRef.current = true;
    dispatch({ type: "start" });
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (e) {
      busyRef.current = false;
      dispatch({ type: "failed", problem: micProblem(e) });
      return;
    }
    streamRef.current = stream;
    const wanted = pickRecordingType((t) => (typeof MediaRecorder.isTypeSupported === "function" ? MediaRecorder.isTypeSupported(t) : false));
    let rec: MediaRecorder;
    try {
      rec = wanted ? new MediaRecorder(stream, { mimeType: wanted }) : new MediaRecorder(stream);
    } catch {
      releaseMic();
      busyRef.current = false;
      dispatch({ type: "failed", problem: "unsupported" });
      return;
    }
    const chunks: Blob[] = [];
    rec.ondataavailable = (e: BlobEvent) => {
      if (e.data && e.data.size > 0) chunks.push(e.data);
    };
    rec.onstop = () => {
      clearTimers();
      releaseMic();
      recorderRef.current = null;
      busyRef.current = false;
      const type = rec.mimeType || wanted || "audio/webm";
      const blob = new Blob(chunks, { type });
      if (blob.size === 0) {
        dispatch({ type: "failed", problem: "empty" });
        return;
      }
      revoke();
      const url = URL.createObjectURL(blob);
      takeUrlRef.current = url;
      const take = { blob, url, type };
      dispatch({ type: "stopped", take });
      callbacks.current.onStopped?.(take);
    };
    recorderRef.current = rec;
    rec.start();
    dispatch({ type: "recording" });
    callbacks.current.onRecording?.();
    for (let s = 1; s <= maxSeconds; s++) {
      timersRef.current.push(setTimeout(() => (s === maxSeconds ? stop() : dispatch({ type: "tick", seconds: s })), s * 1000));
    }
  }, [maxSeconds, stop]);

  const discard = useCallback(() => {
    if (recorderRef.current) return;
    revoke();
    dispatch({ type: "discard" });
  }, []);

  const clearProblem = useCallback(() => dispatch({ type: "clearProblem" }), []);

  return { state, start, stop, discard, clearProblem };
}
