/**
 * P2 audio in the reviewer desk: the "Needs audio" queue (counts, Nandi first as the API sends
 * it, record from the queue), the listen check of a synthetic draft, and the helpers. fetch is a
 * fake; the texts are the Nandi seed content's own words (content/lexicon/kln-nandi.jsonl).
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NeedsAudioDesk, needsAudioTags } from "@/app/reviewer/audio/NeedsAudioDesk";
import { LISTEN_MESSAGES, ListenCheck } from "@/app/reviewer/voice/ListenCheck";
import type { ListenClip, NeedsAudioPage, NeedsAudioTarget, VoiceInfo } from "@/lib/trust/types";
import { nativeShare, recordingPath } from "@/lib/voice/api";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }), usePathname: () => "/reviewer/audio" }));

const CLIP: ListenClip = {
  id: "clip-1",
  url: "https://audio.example/clip-1.opus?sig",
  content_type: "audio/ogg; codecs=opus",
  speaker: "Kakara (KalenjinAI), synthetic",
  status: "pending",
  sounds_right: 0,
  doesnt_sound_right: 0,
  created_at: "2026-11-24T10:00:00Z",
};

const word = (over: Partial<NeedsAudioTarget> = {}): NeedsAudioTarget => ({
  kind: "lexeme",
  id: "kln-nandi.chamgei",
  lang: "kln-nandi",
  text: "Chamgei",
  gloss_en: "hello",
  covers: 1,
  served: null,
  listen: null,
  ...over,
});

const PAGE: NeedsAudioPage = {
  languages: [
    { lang: "kln-nandi", name: "Nandi", words: 5, words_native: 1, items: 5, items_native: 1, drafts_to_check: 1 },
    { lang: "sw", name: "Kiswahili", words: 40, words_native: 0, items: 30, items_native: 2, drafts_to_check: 0 },
  ],
  targets: [word(), word({ id: "kln-nandi.saisere", text: "Saisere", gloss_en: "bye bye, goodbye", listen: "pending" })],
  total: 2,
};

const VOICE: VoiceInfo = { target: "lexeme", target_id: "kln-nandi.chamgei", needs_audio: true, text: "Chamgei", consent: true, recording: null, covers: 1, served: null, listen: null };

let calls: Array<{ url: string; method: string; body: unknown }>;
const played: string[] = [];

function respond(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

beforeEach(() => {
  calls = [];
  played.length = 0;
  document.cookie = "tamka_csrf=csrf-token";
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
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const method = init.method ?? "GET";
      calls.push({ url, method, body: init.body });
      const listen = /\/reviewer\/clips\/([^/]+)\/listen$/.exec(url);
      if (listen && method === "POST") {
        const verdict = (JSON.parse(init.body as string) as { verdict: string }).verdict;
        return respond(200, verdict === "sounds_right" ? { ...CLIP, status: "approved", sounds_right: 1 } : { ...CLIP, status: "rejected", doesnt_sound_right: 1 });
      }
      if (url.includes("/reviewer/lexemes/kln-nandi.saisere/voice")) return respond(200, { ...VOICE, target_id: "kln-nandi.saisere", text: "Saisere", listen: CLIP });
      if (url.includes("/reviewer/lexemes/") && url.endsWith("/voice")) return respond(200, VOICE);
      if (url.includes("/reviewer/needs-audio")) return respond(200, PAGE);
      return respond(404, { error: { code: "not_found", message: "nope" } });
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("helpers", () => {
  it("says how much has native audio, per language", () => {
    expect(nativeShare(PAGE.languages[0]!)).toBe("Nandi: 1 of 5 words have native audio; 1 of 5 lesson items");
    expect(nativeShare({ ...PAGE.languages[0]!, words: 1, words_native: 0, items: 0, items_native: 0 })).toBe("Nandi: 0 of 1 word has native audio");
  });

  it("records a task, an item or a word at its own path", () => {
    expect(recordingPath({ kind: "task", id: "t-1" })).toBe("/reviewer/tasks/t-1/recording");
    expect(recordingPath({ kind: "item", id: "kln-nandi.u01.l01.i01" })).toBe("/reviewer/items/kln-nandi.u01.l01.i01/recording");
    expect(recordingPath({ kind: "lexeme", id: "kln-nandi.chamgei" })).toBe("/reviewer/lexemes/kln-nandi.chamgei/recording");
  });

  it("tags what learners hear now and the draft's state", () => {
    expect(needsAudioTags(word({ covers: 2 }))).toEqual(["Plays in 2 items"]);
    expect(needsAudioTags(word({ covers: 0, listen: "pending" }))).toEqual(["Listen check"]);
    expect(needsAudioTags(word({ covers: 0, listen: "approved", served: "synthetic" }))).toEqual(["Synthetic voice for now"]);
    expect(needsAudioTags(word({ covers: 0, listen: "rejected" }))).toEqual(["Draft rejected"]);
  });
});

describe("ListenCheck", () => {
  it("plays the draft, then 'Sounds right' approves it", async () => {
    const onChange = vi.fn();
    render(<ListenCheck clip={CLIP} text="Saisere" lang="kln-nandi" onChange={onChange} />);
    expect(screen.getByText("Saisere").getAttribute("lang")).toBe("kln");
    await act(async () => screen.getByRole("button", { name: "Play the synthetic clip" }).click());
    expect(played).toEqual([CLIP.url]);
    await act(async () => screen.getByRole("button", { name: "Sounds right" }).click());
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.url).toBe("/api/v1/reviewer/clips/clip-1/listen");
    expect(JSON.parse(post.body as string)).toEqual({ verdict: "sounds_right" });
    expect(screen.getByRole("status").textContent).toBe(LISTEN_MESSAGES.approved);
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ status: "approved" }));
    // Approved: only "Doesn't sound right" is left.
    expect(screen.queryByRole("button", { name: "Sounds right" })).toBeNull();
    expect(screen.getByRole("button", { name: "Doesn't sound right" })).toBeTruthy();
  });

  it("'Doesn't sound right' sends the note and takes the clip out", async () => {
    render(<ListenCheck clip={CLIP} text="Saisere" lang="kln-nandi" />);
    fireEvent.change(screen.getByLabelText("Note (optional)"), { target: { value: "  wrong stress " } });
    await act(async () => screen.getByRole("button", { name: "Doesn't sound right" }).click());
    const post = calls.find((c) => c.method === "POST")!;
    expect(JSON.parse(post.body as string)).toEqual({ verdict: "doesnt_sound_right", note: "wrong stress" });
    expect(screen.getByRole("status").textContent).toBe(LISTEN_MESSAGES.rejected);
    expect(screen.queryByRole("button", { name: /sound right/ })).toBeNull();
  });

  it("has no axe violations", async () => {
    const { container } = render(<ListenCheck clip={CLIP} text="Saisere" lang="kln-nandi" />);
    const rules = { rules: { "color-contrast": { enabled: false } } };
    expect((await axe.run(container, rules)).violations.map((v) => v.id)).toEqual([]);
  });
});

describe("NeedsAudioDesk", () => {
  const languages = { "kln-nandi": ["standard"], sw: ["standard"] };

  it("shows the counts and the queue, and loads the recorder for the first entry", async () => {
    render(<NeedsAudioDesk initial={PAGE} languages={languages} lang="" />);
    const counts = screen.getByRole("list", { name: "Native audio so far" });
    expect(within(counts).getByText("Nandi: 1 of 5 words have native audio; 1 of 5 lesson items")).toBeTruthy();
    expect(within(counts).getByText("1 draft to listen to")).toBeTruthy();
    const queue = screen.getByRole("navigation", { name: "Needs audio" });
    const entries = within(queue).getAllByRole("button");
    expect(entries.map((b) => b.getAttribute("data-target-id"))).toEqual(["kln-nandi.chamgei", "kln-nandi.saisere"]);
    expect(entries[0]!.getAttribute("aria-current")).toBe("true");
    expect(screen.getByRole("heading", { name: "Record this Nandi word" })).toBeTruthy();
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/reviewer/lexemes/kln-nandi.chamgei/voice"))).toBe(true));
  });

  it("picking a word with a draft shows its listen check", async () => {
    render(<NeedsAudioDesk initial={PAGE} languages={languages} lang="kln-nandi" />);
    await act(async () => screen.getAllByRole("button", { name: /Saisere/ })[0]!.click());
    await waitFor(() => expect(document.querySelector("[data-listen-check='pending']")).not.toBeNull());
  });
});
