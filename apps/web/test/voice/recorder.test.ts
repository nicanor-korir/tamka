/**
 * The upload-free recording core (lib/voice/recorder.ts) shared by the reviewer recorder (M7-08)
 * and the learner's Speak (M7-06): the state machine, mic error mapping and type choice.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  MAX_SECONDS,
  canRecord,
  initialRecorderState,
  micProblem,
  pickRecordingType,
  recorderReducer,
  type RecorderEvent,
  type RecorderState,
  type Take,
} from "@/lib/voice/recorder";

const take = (url = "blob:take-1"): Take => ({ blob: new Blob(["x"], { type: "audio/webm" }), url, type: "audio/webm" });
const run = (events: RecorderEvent[], from: RecorderState = initialRecorderState) => events.reduce(recorderReducer, from);

describe("recorderReducer", () => {
  it("idle → starting → recording → ticks → recorded with the take", () => {
    let s = run([{ type: "start" }]);
    expect(s).toMatchObject({ phase: "starting", problem: null });
    s = run([{ type: "recording" }, { type: "tick", seconds: 3 }], s);
    expect(s).toMatchObject({ phase: "recording", seconds: 3 });
    const t = take();
    s = recorderReducer(s, { type: "stopped", take: t });
    expect(s).toEqual({ phase: "recorded", seconds: 0, take: t, problem: null });
  });

  it("a mic failure goes back to idle, or keeps an earlier take", () => {
    expect(run([{ type: "start" }, { type: "failed", problem: "denied" }])).toMatchObject({ phase: "idle", problem: "denied", take: null });
    const t = take();
    const recorded = run([{ type: "start" }, { type: "recording" }, { type: "stopped", take: t }]);
    expect(run([{ type: "start" }, { type: "failed", problem: "noMic" }], recorded)).toMatchObject({ phase: "recorded", take: t, problem: "noMic" });
  });

  it("starting again clears the problem; a second start while recording is ignored", () => {
    const failed = run([{ type: "start" }, { type: "failed", problem: "denied" }]);
    expect(recorderReducer(failed, { type: "start" })).toMatchObject({ phase: "starting", problem: null });
    const recording = run([{ type: "start" }, { type: "recording" }, { type: "tick", seconds: 2 }]);
    expect(recorderReducer(recording, { type: "start" })).toBe(recording);
  });

  it("ticks and 'recording' only count in their phase", () => {
    expect(recorderReducer(initialRecorderState, { type: "tick", seconds: 4 })).toBe(initialRecorderState);
    expect(recorderReducer(initialRecorderState, { type: "recording" })).toBe(initialRecorderState);
  });

  it("discard forgets the take, but never mid-recording", () => {
    const recorded = run([{ type: "start" }, { type: "recording" }, { type: "stopped", take: take() }]);
    expect(recorderReducer(recorded, { type: "discard" })).toMatchObject({ phase: "idle", take: null });
    const recording = run([{ type: "start" }, { type: "recording" }]);
    expect(recorderReducer(recording, { type: "discard" })).toBe(recording);
  });

  it("clearProblem", () => {
    const failed = run([{ type: "start" }, { type: "failed", problem: "empty" }]);
    expect(recorderReducer(failed, { type: "clearProblem" }).problem).toBeNull();
    expect(recorderReducer(initialRecorderState, { type: "clearProblem" })).toBe(initialRecorderState);
  });
});

describe("micProblem", () => {
  const err = (name: string) => Object.assign(new Error(name), { name });
  it("maps getUserMedia rejections", () => {
    expect(micProblem(err("NotAllowedError"))).toBe("denied");
    expect(micProblem(err("SecurityError"))).toBe("denied");
    expect(micProblem(err("NotFoundError"))).toBe("noMic");
    expect(micProblem(err("OverconstrainedError"))).toBe("noMic");
    expect(micProblem(err("AbortError"))).toBe("micFailed");
    expect(micProblem("nope")).toBe("micFailed");
  });
});

describe("pickRecordingType and canRecord", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("prefers Opus in WebM, then falls back (Safari: mp4)", () => {
    expect(pickRecordingType(() => true)).toBe("audio/webm;codecs=opus");
    expect(pickRecordingType((t) => t === "audio/mp4")).toBe("audio/mp4");
    expect(
      pickRecordingType(() => {
        throw new Error("no");
      }),
    ).toBeUndefined();
  });

  it("needs both getUserMedia and MediaRecorder", () => {
    Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia: () => Promise.resolve() }, configurable: true });
    vi.stubGlobal("MediaRecorder", undefined);
    expect(canRecord()).toBe(false);
    vi.stubGlobal("MediaRecorder", class {});
    expect(canRecord()).toBe(true);
    Object.defineProperty(navigator, "mediaDevices", { value: undefined, configurable: true });
    expect(canRecord()).toBe(false);
  });

  it("caps a take at 10 seconds", () => {
    expect(MAX_SECONDS).toBe(10);
  });
});
