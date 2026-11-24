/**
 * M7-06 Speak (self-compare) in the lesson player: record, stop, play your take next to the clip.
 * Nothing is uploaded or stored (CLAUDE.md rule 5): no fetch carries audio, no attempt is sent,
 * the take is an object URL revoked when the item changes, and the mic is released on Stop.
 * MediaRecorder and getUserMedia are fakes (the e2e uses Chromium's fake microphone).
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LessonPlayer } from "@/app/lesson/[id]/LessonPlayer";
import { SPEAK_COPY } from "@/app/lesson/[id]/SpeakPanel";
import { lessonSource } from "@/lib/lesson/source";
import type { ItemDTO } from "@/lib/lesson/types";
import { MIC_MESSAGES } from "@/lib/voice/recorder";
import { chooseMeaning, chooseTarget, lesson, listenType, result } from "./fixtures";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));

class FakeRecorder {
  static instances: FakeRecorder[] = [];
  static isTypeSupported = (t: string) => t.startsWith("audio/webm");
  state: "inactive" | "recording" = "inactive";
  mimeType: string;
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  constructor(
    readonly stream: unknown,
    opts?: { mimeType?: string },
  ) {
    this.mimeType = opts?.mimeType ?? "audio/webm";
    FakeRecorder.instances.push(this);
  }
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob([new Uint8Array([0x1a, 0x45, 0xdf, 0xa3])], { type: this.mimeType }) });
    this.onstop?.();
  }
}

const played: string[] = [];
class FakeAudio {
  src = "";
  currentTime = 0;
  playbackRate = 1;
  defaultPlaybackRate = 1;
  onplaying: (() => void) | null = null;
  onpause: (() => void) | null = null;
  play() {
    played.push(this.src);
    this.onplaying?.();
    return Promise.resolve();
  }
  pause() {
    this.onpause?.();
  }
}

const trackStop = vi.fn();
let getUserMedia: ReturnType<typeof vi.fn>;
let fetchMock: ReturnType<typeof vi.fn>;
let takes = 0;

beforeEach(() => {
  FakeRecorder.instances = [];
  played.length = 0;
  takes = 0;
  trackStop.mockReset();
  document.cookie = "tamka_csrf=tok123";
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  vi.stubGlobal("Audio", FakeAudio);
  getUserMedia = vi.fn(async () => ({ getTracks: () => [{ stop: trackStop }] }));
  Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia }, configurable: true });
  URL.createObjectURL = vi.fn(() => `blob:take-${++takes}`);
  URL.revokeObjectURL = vi.fn();
  fetchMock = vi.fn(async (url: string) =>
    url === "/api/v1/attempts" ? new Response(JSON.stringify(result()), { status: 200 }) : new Response("{}", { status: 404 }),
  );
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  localStorage.clear();
  document.cookie = "tamka_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const click = async (name: string | RegExp) => {
  await act(async () => {
    button(name).click();
  });
};

function play(items: ItemDTO[]) {
  return render(<LessonPlayer source={lessonSource(lesson(items))} />);
}

async function openSpeak() {
  await click("Speak");
  await screen.findByRole("heading", { level: 2, name: "Say it yourself" });
}

/** No request may carry audio: no Blob body, no audio content type, nothing to a recording path. */
function expectNoAudioSent() {
  for (const [url, init] of fetchMock.mock.calls as Array<[string, RequestInit | undefined]>) {
    expect(url).not.toMatch(/record/);
    expect(init?.body).not.toBeInstanceOf(Blob);
    const headers = (init?.headers ?? {}) as Record<string, string>;
    expect(headers["Content-Type"] ?? "").not.toMatch(/^audio\//);
  }
}

describe("Speak: where it shows", () => {
  it("on a choose_meaning item with a clip and on a listening item; not on choose_target", async () => {
    play([chooseMeaning, chooseTarget, listenType]);
    expect(button("Speak")).toBeTruthy();
    cleanup();
    play([chooseTarget]);
    expect(screen.queryByRole("button", { name: "Speak" })).toBeNull();
    cleanup();
    play([listenType]);
    expect(button("Speak")).toBeTruthy();
  });

  it("not without a clip", () => {
    play([{ ...chooseMeaning, audio_url: undefined, audio_source: undefined }]);
    expect(screen.queryByRole("button", { name: "Speak" })).toBeNull();
  });

  it("is hidden where the browser can't record, and the item still works", async () => {
    vi.stubGlobal("MediaRecorder", undefined);
    play([chooseMeaning]);
    expect(screen.queryByRole("button", { name: "Speak" })).toBeNull();
    act(() => void fireEvent.keyDown(window, { key: "1" }));
    await click("Check");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/v1/attempts", expect.anything()));
  });
});

describe("Speak: record, stop, compare", () => {
  it("records, releases the mic on Stop, plays the take and the clip, and sends nothing", async () => {
    play([chooseMeaning]);
    await openSpeak();
    expect(document.activeElement).toBe(button("Record"));
    expect(screen.getByText(SPEAK_COPY.privacy)).toBeTruthy();

    await click("Record");
    expect(getUserMedia).toHaveBeenCalledWith({ audio: true });
    expect(document.activeElement).toBe(button("Stop")); // the same button keeps focus
    expect(button("Stop").hasAttribute("disabled")).toBe(false);
    expect(FakeRecorder.instances[0]!.mimeType).toBe("audio/webm;codecs=opus");
    expect(screen.getByRole("status").textContent).toBe(SPEAK_COPY.recording);
    expect(screen.getByText("Recording: 0 of 10 seconds")).toBeTruthy();
    expect((button(/Play the clip/) as HTMLButtonElement).disabled).toBe(true); // no clip into the mic

    await click("Stop");
    expect(trackStop).toHaveBeenCalled(); // the mic indicator goes out
    expect(screen.getByRole("status").textContent).toBe(SPEAK_COPY.stopped);
    await waitFor(() => expect(document.activeElement).toBe(button("Play your take")));

    await click("Play your take");
    await click("Play the clip (synthetic voice)");
    expect(played).toEqual(["blob:take-1", chooseMeaning.audio_url]);

    // Not graded, not uploaded: no attempt, and nothing carries audio.
    expect(fetchMock.mock.calls.filter(([url]) => String(url).includes("/attempts"))).toEqual([]);
    expectNoAudioSent();
  });

  it("records again, revoking the earlier take", async () => {
    play([chooseMeaning]);
    await openSpeak();
    await click("Record");
    await click("Stop");
    await click("Record again");
    await click("Stop");
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:take-1");
    await click("Play your take");
    expect(played).toEqual(["blob:take-2"]);
  });

  it("stops by itself after 10 seconds", async () => {
    vi.useFakeTimers();
    play([chooseMeaning]);
    await act(async () => button("Speak").click());
    await act(async () => {
      await vi.dynamicImportSettled();
    });
    await click("Record");
    act(() => vi.advanceTimersByTime(4000));
    expect(screen.getByText("Recording: 4 of 10 seconds")).toBeTruthy();
    act(() => vi.advanceTimersByTime(6000));
    expect(FakeRecorder.instances[0]!.state).toBe("inactive");
    expect(trackStop).toHaveBeenCalled();
    expect(button("Play your take")).toBeTruthy();
  });

  it("the next item drops the take and releases a live mic", async () => {
    play([chooseMeaning, chooseTarget]);
    await openSpeak();
    await click("Record");
    await click("Stop");
    await click("Record again");
    expect(FakeRecorder.instances[1]!.state).toBe("recording");

    // Answer and continue while still recording.
    act(() => void fireEvent.keyDown(window, { key: "1" }));
    await click("Check");
    await screen.findByRole("button", { name: "Continue" });
    await click("Continue");
    expect(screen.getByRole("heading", { level: 1, name: "How do you say this?" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Say it yourself" })).toBeNull();
    expect(FakeRecorder.instances[1]!.state).toBe("inactive");
    expect(trackStop).toHaveBeenCalledTimes(2);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:take-1");
    // One attempt, carrying the chosen answer, not audio.
    const posted = fetchMock.mock.calls.filter(([url]) => url === "/api/v1/attempts") as Array<[string, RequestInit]>;
    expect(posted).toHaveLength(1);
    expect(JSON.parse(String(posted[0]![1].body)).answer).toEqual({ choice: 0 });
    expectNoAudioSent();
  });

  it("has no axe violations, idle and with a take", async () => {
    play([chooseMeaning]);
    await openSpeak();
    const panel = document.querySelector("[data-speak]")!;
    const rules = { rules: { "color-contrast": { enabled: false } } };
    expect((await axe.run(panel, rules)).violations.map((v) => v.id)).toEqual([]);
    await click("Record");
    await click("Stop");
    expect((await axe.run(panel, rules)).violations.map((v) => v.id)).toEqual([]);
  });
});

describe("Speak: microphone problems", () => {
  it("a blocked microphone says so clearly, and the lesson carries on", async () => {
    getUserMedia.mockRejectedValueOnce(Object.assign(new Error("denied"), { name: "NotAllowedError" }));
    play([chooseMeaning]);
    await openSpeak();
    await click("Record");
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain(SPEAK_COPY.blockedTitle);
    expect(alert.textContent).toContain(MIC_MESSAGES.denied);
    expect(alert.textContent).toContain(SPEAK_COPY.carryOn);
    expect(button("Record")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("");

    act(() => void fireEvent.keyDown(window, { key: "1" }));
    await click("Check");
    await screen.findByRole("button", { name: "Continue" });
  });

  it("no microphone", async () => {
    getUserMedia.mockRejectedValueOnce(Object.assign(new Error("none"), { name: "NotFoundError" }));
    play([listenType]);
    await openSpeak();
    await click("Record");
    expect(screen.getByRole("alert").textContent).toContain(MIC_MESSAGES.noMic);
  });

  it("getUserMedia missing: a short note, no Record button", async () => {
    Object.defineProperty(navigator, "mediaDevices", { value: undefined, configurable: true });
    play([chooseMeaning]);
    await openSpeak();
    await click("Record");
    expect(screen.getByRole("alert").textContent).toContain(MIC_MESSAGES.unsupported);
    expect(screen.queryByRole("button", { name: "Record" })).toBeNull();
    expect(button(/Play the clip/)).toBeTruthy();
  });
});
