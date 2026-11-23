/**
 * M7-08 reviewer recorder: the one-time consent gate, record → stop → replay → upload → delete,
 * clear messages when the microphone is denied or recording isn't supported, the lazy recorder on
 * the task card and "Withdraw voice consent". MediaRecorder and getUserMedia are fakes; the
 * text to read ("tatu") is the fixture item's prompt (content/sw/unit-02-market.json).
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TaskCard } from "@/app/reviewer/TaskCard";
import { MESSAGES, VoiceRecorder } from "@/app/reviewer/voice/VoiceRecorder";
import { VoiceConsentStatus } from "@/app/reviewer/voice/VoiceConsentStatus";
import type { Recording, VoiceInfo } from "@/lib/trust/types";
import { detail } from "./fixtures";

const WEBM_HEADER = new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 0x01, 0x02]);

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
    this.ondataavailable?.({ data: new Blob([WEBM_HEADER], { type: this.mimeType }) });
    this.onstop?.();
  }
}

const played: string[] = [];
const trackStop = vi.fn();
let getUserMedia: ReturnType<typeof vi.fn>;
let fetchMock: ReturnType<typeof vi.fn>;
let calls: Array<{ url: string; method: string; body: unknown; headers: Record<string, string> }>;

const RECORDING: Recording = {
  id: "rec-1",
  item_id: "sw.u02.l01.i01",
  url: "https://audio.example/rec-1.webm?sig",
  content_type: "audio/webm",
  speaker: null,
  created_at: "2026-11-23T10:00:00Z",
};

function respond(status: number, body: unknown): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

beforeEach(() => {
  FakeRecorder.instances = [];
  played.length = 0;
  calls = [];
  document.cookie = "tamka_csrf=csrf-token";
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  vi.stubGlobal(
    "Audio",
    class {
      constructor(readonly src = "") {}
      play() {
        played.push(this.src);
        return Promise.resolve();
      }
      pause() {}
    },
  );
  getUserMedia = vi.fn(async () => ({ getTracks: () => [{ stop: trackStop }] }));
  Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia }, configurable: true });
  URL.createObjectURL = vi.fn(() => "blob:take-1");
  URL.revokeObjectURL = vi.fn();
  fetchMock = vi.fn(async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    calls.push({ url, method, body: init.body, headers: (init.headers ?? {}) as Record<string, string> });
    if (url.endsWith("/reviewer/voice-consent") && method === "POST") return respond(201, { consent: { id: "c1" }, recordings: 0 });
    if (url.endsWith("/reviewer/voice-consent") && method === "DELETE") return respond(200, { deleted_recordings: 2 });
    if (url.endsWith("/recording") && method === "POST") return respond(201, RECORDING);
    if (url.includes("/reviewer/recordings/") && method === "DELETE") return respond(204, null);
    const confirmed = /\/reviewer\/recordings\/([^/]+)\/confirm$/.exec(url);
    if (confirmed && method === "POST") return respond(200, { ...RECORDING, id: confirmed[1], item_revision: 2, stale: false });
    return respond(404, { error: { code: "not_found", message: "nope" } });
  });
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const voice = (over: Partial<VoiceInfo> = {}): VoiceInfo => ({ needs_audio: true, text: "tatu", consent: false, recording: null, ...over });

function renderRecorder(v: VoiceInfo = voice(), onChange = vi.fn()) {
  render(<VoiceRecorder taskId="task-1" lang="sw" dialects={["standard"]} voice={v} verified={false} onChange={onChange} />);
  return onChange;
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const click = async (name: string | RegExp) => {
  await act(async () => {
    button(name).click();
  });
};

describe("VoiceRecorder: one-time consent", () => {
  it("shows the exact text to read, in the item's language", () => {
    renderRecorder();
    const text = screen.getByText("tatu");
    expect(text.getAttribute("lang")).toBe("sw");
    expect(screen.getByText("Read exactly this, at a natural pace:")).toBeTruthy();
  });

  it("Record opens the artboard's intro, then the consent step; Agree needs both required boxes", async () => {
    const onChange = renderRecorder();
    await click("Record");
    expect(getUserMedia).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog", { name: "Lend your voice to Kiswahili" });
    for (const term of ["What we keep", "What for", "Your control"]) expect(within(dialog).getByText(term)).toBeTruthy();
    await click("Continue");

    const consent = screen.getByRole("dialog", { name: "Before you record" });
    const boxes = within(consent).getAllByRole("checkbox") as HTMLInputElement[];
    expect(boxes).toHaveLength(4);
    expect(boxes.every((b) => !b.checked)).toBe(true); // nothing pre-ticked
    expect(document.activeElement).toBe(boxes[0]);
    expect(within(consent).getByText(/already released can't be recalled/)).toBeTruthy();
    const agree = within(consent).getByRole("button", { name: "Agree and continue" }) as HTMLButtonElement;
    expect(agree.disabled).toBe(true);
    act(() => boxes[0]!.click()); // 18 or over
    expect(agree.disabled).toBe(true);
    act(() => boxes[1]!.click()); // training use
    expect(agree.disabled).toBe(false);

    // Credit needs a name.
    act(() => within(consent).getByRole("checkbox", { name: /Credit me by name/ }).click());
    expect(agree.disabled).toBe(true);
    fireEvent.change(within(consent).getByLabelText("Name to credit"), { target: { value: " A. Reviewer " } });
    fireEvent.change(within(consent).getByLabelText("Age range (optional)"), { target: { value: "25-34" } });
    expect(agree.disabled).toBe(false);

    await act(async () => agree.click());
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.url).toBe("/api/v1/reviewer/voice-consent");
    expect(JSON.parse(post.body as string)).toEqual({
      adult: true,
      training: true,
      open_dataset: false,
      credit: true,
      credit_name: "A. Reviewer",
      dialect: null,
      age_range: "25-34",
    });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("status").textContent).toContain("Thank you");
    expect(onChange).toHaveBeenCalled();
  });

  it("Not now closes the dialog without asking anything", async () => {
    renderRecorder();
    await click("Record");
    await click("Not now");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(calls).toHaveLength(0);
  });

  it("has no axe violations in the recorder and both dialog steps", async () => {
    const { container } = render(<VoiceRecorder taskId="task-1" lang="sw" dialects={["standard"]} voice={voice()} verified={false} />);
    const rules = { rules: { "color-contrast": { enabled: false } } };
    expect((await axe.run(container, rules)).violations.map((v) => v.id)).toEqual([]);
    await click("Record");
    expect((await axe.run(document.body, rules)).violations.map((v) => v.id)).toEqual([]);
    await click("Continue");
    expect((await axe.run(document.body, rules)).violations.map((v) => v.id)).toEqual([]);
  });
});

describe("VoiceRecorder: record, replay, upload, delete", () => {
  it("records, stops, plays the take, uploads the raw audio, then plays and deletes the upload", async () => {
    const onChange = renderRecorder(voice({ consent: true }));
    await click("Record");
    expect(getUserMedia).toHaveBeenCalledWith({ audio: true });
    expect(FakeRecorder.instances[0]!.mimeType).toBe("audio/webm;codecs=opus");
    expect(screen.getByRole("status").textContent).toContain("Recording");
    expect(screen.getByText(/Recording: 0 of 10 seconds/)).toBeTruthy();

    await click("Stop");
    expect(trackStop).toHaveBeenCalled(); // the microphone is released
    await click("Play your take");
    expect(played).toEqual(["blob:take-1"]);
    expect(calls).toHaveLength(0); // nothing left the browser yet

    await click("Upload");
    const up = calls[0]!;
    expect(up.url).toBe("/api/v1/reviewer/tasks/task-1/recording");
    expect(up.method).toBe("POST");
    expect(up.headers["Content-Type"]).toBe("audio/webm;codecs=opus");
    expect(up.headers["X-CSRF-Token"]).toBe("csrf-token");
    expect(up.body).toBeInstanceOf(Blob);
    expect(screen.getByRole("status").textContent).toContain("once this item is verified");
    expect(screen.queryByRole("button", { name: "Upload" })).toBeNull();

    await click("Play your recording");
    expect(played.at(-1)).toBe(RECORDING.url);
    await click("Delete recording");
    expect(calls.at(-1)).toMatchObject({ url: "/api/v1/reviewer/recordings/rec-1", method: "DELETE" });
    expect(screen.queryByRole("button", { name: "Play your recording" })).toBeNull();
    expect(screen.getByRole("status").textContent).toContain("Recording deleted");
    expect(onChange).toHaveBeenCalledTimes(2);
  });

  it("stops by itself after 10 seconds", async () => {
    vi.useFakeTimers();
    renderRecorder(voice({ consent: true }));
    await click("Record");
    act(() => vi.advanceTimersByTime(3000));
    expect(screen.getByText(/Recording: 3 of 10 seconds/)).toBeTruthy();
    act(() => vi.advanceTimersByTime(7000));
    expect(FakeRecorder.instances[0]!.state).toBe("inactive");
    expect(button("Upload")).toBeTruthy();
  });

  it("shows an uploaded recording from the task detail, with its credit", () => {
    renderRecorder(voice({ consent: true, recording: { ...RECORDING, speaker: "A. Reviewer" } }));
    expect(screen.getByText(/credited to A. Reviewer/)).toBeTruthy();
    expect(button("Delete recording")).toBeTruthy();
  });

  it("an upload refused for missing consent opens the consent dialog", async () => {
    fetchMock.mockImplementationOnce(async () => respond(403, { error: { code: "consent_required", message: "Agree first." } }));
    renderRecorder(voice({ consent: true }));
    await click("Record");
    await click("Stop");
    await click("Upload");
    expect(screen.getByRole("dialog", { name: "Lend your voice to Kiswahili" })).toBeTruthy();
  });
});

describe("VoiceRecorder: a recording for an earlier version (owner decision 2026-11-23)", () => {
  const stale: Recording = { ...RECORDING, item_revision: 1, stale: true };

  it("marks your stale recording and confirms it for this version", async () => {
    const onChange = renderRecorder(voice({ consent: true, recording: stale }));
    expect(screen.getByText(/Recorded for an earlier version — confirm or re-record/)).toBeTruthy();
    await click("Confirm it still fits");
    expect(calls.at(-1)).toMatchObject({ url: "/api/v1/reviewer/recordings/rec-1/confirm", method: "POST" });
    expect(calls.at(-1)!.headers["X-CSRF-Token"]).toBe("csrf-token");
    expect(screen.queryByText(/Recorded for an earlier version/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Confirm it still fits" })).toBeNull();
    expect(screen.getByRole("status").textContent).toContain("Confirmed for this version");
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it("a current recording has nothing to confirm", () => {
    renderRecorder(voice({ consent: true, recording: { ...RECORDING, item_revision: 2, stale: false } }));
    expect(screen.queryByRole("button", { name: "Confirm it still fits" })).toBeNull();
  });

  it("a lead sees other reviewers' earlier-version recordings and can confirm them", async () => {
    renderRecorder(voice({ consent: true, earlier_version: [{ ...stale, id: "rec-9", speaker: "A. Reviewer" }] }));
    const list = screen.getByText(/Other reviewers' recordings/).closest("[data-earlier-version]") as HTMLElement;
    expect(within(list).getByText(/for revision 1/)).toBeTruthy();
    await act(async () => {
      within(list).getByRole("button", { name: "Play recording 1" }).click();
    });
    expect(played.at(-1)).toBe(RECORDING.url);
    await act(async () => {
      within(list).getByRole("button", { name: "Confirm recording 1 still fits" }).click();
    });
    expect(calls.at(-1)).toMatchObject({ url: "/api/v1/reviewer/recordings/rec-9/confirm", method: "POST" });
    expect(screen.queryByText(/Other reviewers' recordings/)).toBeNull();
  });

  it("has no axe violations with a stale recording", async () => {
    const { container } = render(
      <VoiceRecorder taskId="task-1" lang="sw" dialects={["standard"]} voice={voice({ consent: true, recording: stale, earlier_version: [{ ...stale, id: "rec-9" }] })} verified />,
    );
    const results = await axe.run(container);
    expect(results.violations).toEqual([]);
  });
});

describe("VoiceRecorder: microphone problems", () => {
  it("says clearly when the microphone is blocked", async () => {
    getUserMedia.mockRejectedValueOnce(Object.assign(new Error("denied"), { name: "NotAllowedError" }));
    renderRecorder(voice({ consent: true }));
    await click("Record");
    expect(screen.getByRole("alert").textContent).toBe(MESSAGES.denied);
    expect(button("Record")).toBeTruthy();
  });

  it("says when there's no microphone", async () => {
    getUserMedia.mockRejectedValueOnce(Object.assign(new Error("none"), { name: "NotFoundError" }));
    renderRecorder(voice({ consent: true }));
    await click("Record");
    expect(screen.getByRole("alert").textContent).toBe(MESSAGES.noMic);
  });

  it("says when the browser can't record", async () => {
    vi.stubGlobal("MediaRecorder", undefined);
    renderRecorder(voice({ consent: true }));
    await click("Record");
    expect(screen.getByRole("alert").textContent).toBe(MESSAGES.unsupported);
    expect(getUserMedia).not.toHaveBeenCalled();
  });
});

describe("TaskCard: the recorder is loaded on demand", () => {
  it("items that need audio get the recorder; others don't", async () => {
    render(<TaskCard detail={detail("choose_meaning", { voice: voice() })} busy={false} onDecide={vi.fn()} />);
    expect(await screen.findByRole("heading", { name: "Record it in your voice" })).toBeTruthy();
    cleanup();
    render(<TaskCard detail={detail("choose_target", { voice: voice({ needs_audio: false, text: null }) })} busy={false} onDecide={vi.fn()} />);
    expect(screen.queryByRole("heading", { name: "Record it in your voice" })).toBeNull();
  });

  it("keys inside the consent dialog never decide the task", async () => {
    const onDecide = vi.fn();
    render(<TaskCard detail={detail("choose_meaning", { voice: voice() })} busy={false} onDecide={onDecide} />);
    await screen.findByRole("heading", { name: "Record it in your voice" });
    await click("Record");
    await click("Continue");
    const box = screen.getAllByRole("checkbox", { name: /18 or over/ })[0]!;
    fireEvent.keyDown(box, { key: "a" });
    fireEvent.keyDown(box, { key: "r" });
    expect(onDecide).not.toHaveBeenCalled();
  });
});

describe("VoiceConsentStatus: withdraw", () => {
  const given = {
    consent: { id: "c1", adult: true, training: true, open_dataset: false, credit: false, credit_name: null, dialect: null, age_range: null, consent_version: "voice-v1", created_at: "2026-11-23T10:00:00Z" },
    recordings: 2,
  };

  it("asks once more, then deletes everything", async () => {
    const onWithdrawn = vi.fn();
    render(<VoiceConsentStatus initial={given} onWithdrawn={onWithdrawn} />);
    expect(screen.getByText(/You agreed to record on 2026-11-23. 2 recordings in Tamka./)).toBeTruthy();
    await click("Withdraw voice consent");
    expect(calls).toHaveLength(0);
    expect(screen.getByText(/deletes all 2 recordings/)).toBeTruthy();
    expect(document.activeElement).toBe(button("Yes, withdraw and delete"));
    await click("Yes, withdraw and delete");
    expect(calls[0]).toMatchObject({ url: "/api/v1/reviewer/voice-consent", method: "DELETE" });
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Consent withdrawn. 2 recordings deleted."));
    expect(screen.queryByRole("button", { name: "Withdraw voice consent" })).toBeNull();
    expect(onWithdrawn).toHaveBeenCalled();
  });

  it("Cancel keeps everything", async () => {
    render(<VoiceConsentStatus initial={given} />);
    await click("Withdraw voice consent");
    await click("Cancel");
    expect(calls).toHaveLength(0);
    expect(button("Withdraw voice consent")).toBeTruthy();
  });

  it("without consent there's nothing to withdraw", () => {
    render(<VoiceConsentStatus initial={{ consent: null, recordings: 0 }} />);
    expect(screen.getByText(/haven't agreed to record/)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });
});
