import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LessonPlayer } from "@/app/lesson/[id]/LessonPlayer";
import { lessonSource } from "@/lib/lesson/source";
import { SKIP_LISTENING_KEY } from "@/lib/lesson/skipListening";
import type { AttemptResult, ItemDTO } from "@/lib/lesson/types";
import { chooseMeaning, chooseTarget, lesson, listenType, matchPairs, result } from "./fixtures";

const router = { push: vi.fn(), replace: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const played: Array<{ src: string; rate: number }> = [];
class FakeAudio {
  src = "";
  playbackRate = 1;
  defaultPlaybackRate = 1;
  currentTime = 0;
  play() {
    played.push({ src: this.src, rate: this.playbackRate });
    return Promise.resolve();
  }
  pause() {}
}

type Grade = (body: Record<string, unknown>) => AttemptResult;
let grade: Grade;
const attempts: Array<{ body: Record<string, unknown>; headers: Record<string, string> }> = [];

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  attempts.length = 0;
  played.length = 0;
  router.push.mockReset();
  router.replace.mockReset();
  grade = () => result();
  vi.stubGlobal("Audio", FakeAudio);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
      if (url === "/api/v1/attempts") {
        attempts.push({ body, headers: init.headers as Record<string, string> });
        return new Response(JSON.stringify(grade(body)), { status: 200 });
      }
      if (url.endsWith("/complete")) {
        return new Response(JSON.stringify({ xp: 12, accuracy: 0.5, duration_ms: 1000, new_words: [], streak: null }), { status: 200 });
      }
      if (url === "/api/v1/session/guest") return new Response("{}", { status: 200 });
      return new Response(JSON.stringify({ error: { code: "not_found", message: "nope" } }), { status: 404 });
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
  document.cookie = "tamka_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

const key = (k: string, target: Element | Window = window) => act(() => void fireEvent.keyDown(target, { key: k }));
const check = () => screen.getByRole("button", { name: "Check" });
const status = () => screen.getByRole("status");

function play(items: ItemDTO[], lang = "ki") {
  return render(<LessonPlayer source={lessonSource(lesson(items, lang))} />);
}

describe("LessonPlayer: choose items and keyboard", () => {
  it("selects with 1–4, keeps Check disabled until then, and checks with Enter", async () => {
    play([chooseMeaning, chooseTarget]);
    expect(screen.getByRole("heading", { level: 1, name: "What does this mean?" })).toBeTruthy();
    expect(check().hasAttribute("disabled")).toBe(true);

    key("2");
    const option = screen.getByRole("button", { name: /Thank you/ });
    expect(option.getAttribute("aria-pressed")).toBe("true");
    expect(check().hasAttribute("disabled")).toBe(false);
    expect(attempts).toHaveLength(0); // select ≠ submit

    grade = () => result({ verdict: "correct", correct_answer: "Thank you", explanation: "Nĩ wega means 'thank you'." });
    key("Enter");
    await waitFor(() => expect(status().textContent).toContain("Wega mũno!"));
    expect(attempts[0]?.body).toMatchObject({ item_id: chooseMeaning.id, item_revision: 1, context: "lesson", answer: { choice: 1 }, hints_used: 0 });
    expect(attempts[0]?.headers["X-CSRF-Token"]).toBe("tok123");
    expect(attempts[0]?.headers["X-App-Version"]).toMatch(/^web-/);
    expect(status().querySelector('[lang="ki"]')?.textContent).toBe("Wega mũno!");

    key("Enter"); // continue
    expect(screen.getByRole("heading", { level: 1, name: "How do you say this?" })).toBeTruthy();
    expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("1");
  });

  it("marks target-language text with lang attributes and shows the trust badge", () => {
    play([chooseTarget]);
    for (const text of ["Nĩ wega", "Wĩ mwega?", "Tigwo na wega"]) {
      expect(screen.getByText(text).getAttribute("lang")).toBe("ki");
    }
    expect(screen.getByText("Native-verified")).toBeTruthy();
  });

  it("uses kln for Nandi and sw for Kiswahili", () => {
    play([{ ...chooseMeaning, prompt: { text: "Chamgei", audio: true } }], "kln-nandi");
    expect(screen.getByText("Chamgei").getAttribute("lang")).toBe("kln");
    cleanup();
    play([{ ...chooseMeaning, prompt: { text: "Habari yako?", audio: true } }], "sw");
    expect(screen.getByText("Habari yako?").getAttribute("lang")).toBe("sw");
  });

  it("shows an incorrect sheet, re-queues the item at the end, and says so", async () => {
    play([chooseMeaning, chooseTarget]);
    grade = () => result({ verdict: "incorrect", correct_answer: "Thank you" });
    key("1");
    key("Enter");
    await waitFor(() => expect(status().textContent).toContain("Not quite"));
    expect(status().textContent).toContain("Correct answer: Thank you.");
    expect(status().textContent).toContain("It'll come back later in this lesson.");
    expect(screen.getByRole("button", { name: /Are you well\?.*Not this one/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Thank you.*Correct/ })).toBeTruthy();
    key("Enter");
    // chooseTarget, then chooseMeaning again.
    grade = () => result();
    key("1");
    key("Enter");
    await waitFor(() => expect(status()).toBeTruthy());
    key("Enter");
    expect(screen.getByRole("heading", { level: 1, name: "What does this mean?" })).toBeTruthy();
  });

  it("plays audio and labels synthetic voices", () => {
    play([chooseMeaning]);
    expect(screen.getByText("Synthetic voice")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Play Nĩ wega (synthetic voice)" }));
    expect(played).toEqual([{ src: chooseMeaning.audio_url, rate: 1 }]);
  });

  it("shows 'Audio coming soon' and skips listening items when audio is missing", () => {
    const noAudio = { ...chooseMeaning, audio_status: "missing" as const, audio_url: undefined, audio_source: undefined };
    const noClip = { ...listenType, audio_status: "missing" as const, audio_url: undefined, audio_source: undefined };
    play([noAudio, noClip]);
    expect(screen.getByText("Audio coming soon")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Play/ })).toBeNull();
    expect(screen.getByRole("progressbar").getAttribute("aria-valuemax")).toBe("1");
    expect(screen.queryByRole("button", { name: "Can't listen now" })).toBeNull();
  });

  it("asks before quitting, in the page, and Escape cancels", async () => {
    play([chooseMeaning]);
    fireEvent.click(screen.getByRole("button", { name: "Quit lesson" }));
    // The dialog loads on demand (M7-02 JS budget).
    const dialog = await screen.findByRole("alertdialog", { name: "Quit this lesson?" });
    await waitFor(() => expect(document.activeElement?.textContent).toBe("Keep learning"));
    key("Escape", dialog);
    expect(screen.queryByRole("alertdialog")).toBeNull();

    key("Escape"); // Escape in the lesson opens it again
    expect(await screen.findByRole("alertdialog")).toBeTruthy();
    // The X and the dialog's button share a name; the dialog's is the last one.
    const quit = screen.getAllByRole("button", { name: "Quit lesson" });
    fireEvent.click(quit[quit.length - 1]!);
    expect(router.push).toHaveBeenCalledWith("/learn");
  });
});

describe("LessonPlayer: listen_type (M2-05)", () => {
  it("inserts ĩ at the caret, keeps focus, and submits NFC text", async () => {
    play([listenType]);
    const input = screen.getByLabelText("Your answer") as HTMLInputElement;
    expect(document.activeElement).toBe(input);
    fireEvent.change(input, { target: { value: "W mwega?" } });
    input.setSelectionRange(1, 1);
    fireEvent.click(screen.getByRole("button", { name: "Insert ĩ" }));
    expect(input.value).toBe("Wĩ mwega?");
    expect(input.selectionStart).toBe(2);
    expect(document.activeElement).toBe(input);

    key("Enter", input);
    await waitFor(() => expect(attempts).toHaveLength(1));
    expect(attempts[0]?.body.answer).toEqual({ text: "Wĩ mwega?" });
  });

  it("normalises decomposed input to NFC", () => {
    play([listenType]);
    const input = screen.getByLabelText("Your answer") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "Wĩ" } });
    expect(input.value).toBe("Wĩ");
  });

  it("does not treat digits typed in the input as option keys", () => {
    play([listenType]);
    const input = screen.getByLabelText("Your answer");
    key("1", input);
    expect(check().hasAttribute("disabled")).toBe(true);
  });

  it("replays at 0.7×", () => {
    play([listenType]);
    fireEvent.click(screen.getByRole("button", { name: "Play slowly, 0.7× speed" }));
    expect(played).toEqual([{ src: listenType.audio_url, rate: 0.7 }]);
  });

  it("M8-03: plays at the learner's speed and hides the hint when translations are off", () => {
    const payload = { ...lesson([listenType]), prefs: { playback_rate: 0.75, show_translations: false } };
    render(<LessonPlayer source={lessonSource(payload)} />);
    fireEvent.click(screen.getByRole("button", { name: "Play the clip (synthetic voice)" }));
    fireEvent.click(screen.getByRole("button", { name: "Play slowly, 0.7× speed" }));
    expect(played).toEqual([
      { src: listenType.audio_url, rate: 0.75 },
      { src: listenType.audio_url, rate: 0.7 },
    ]);
    expect(screen.queryByText(/Hint: it means/)).toBeNull();
    const reveal = screen.getByText("Show the meaning");
    expect(reveal.tagName).toBe("SUMMARY");
    expect(reveal.closest("details")?.textContent).toContain("Are you well?");
  });

  it("M8-03: shows the hint by default", () => {
    play([listenType]);
    expect(screen.getByText(/Hint: it means “Are you well\?”/)).toBeTruthy();
    expect(screen.queryByText("Show the meaning")).toBeNull();
  });

  it("shows the almost sheet in amber with the wrong letter underlined", async () => {
    play([listenType]);
    grade = () => result({ verdict: "almost", correct_answer: "Wĩ mwega?", tip: "Mind the tilde: Wĩ mwega?", diff: [{ pos: 1, expected: "ĩ", got: "i" }] });
    fireEvent.change(screen.getByLabelText("Your answer"), { target: { value: "Wi mwega?" } });
    key("Enter", screen.getByLabelText("Your answer"));
    await waitFor(() => expect(status().textContent).toContain("Almost: mind the tilde"));
    expect(status().classList.contains("is-almost")).toBe(true);
    const wrong = status().querySelectorAll('[data-diff="wrong"]');
    expect([...wrong].map((w) => w.textContent)).toEqual(["ĩ"]);
    expect(wrong[0]?.closest("[lang]")?.getAttribute("lang")).toBe("ki");
    expect(screen.getByRole("button", { name: "Continue" })).toBeTruthy();
  });

  it("only shows the ĩ/ũ key row for Gĩkũyũ", () => {
    play([listenType], "sw");
    expect(screen.queryByRole("group", { name: "Special letters" })).toBeNull();
  });

  it("'Can't listen now' removes listening items and remembers it for 15 minutes", () => {
    play([listenType, chooseTarget]);
    expect(screen.getByRole("progressbar").getAttribute("aria-valuemax")).toBe("2");
    const before = Date.now();
    fireEvent.click(screen.getByRole("button", { name: "Can't listen now" }));
    expect(screen.getByRole("heading", { level: 1, name: "How do you say this?" })).toBeTruthy();
    expect(screen.getByRole("progressbar").getAttribute("aria-valuemax")).toBe("1");
    const until = Number(localStorage.getItem(SKIP_LISTENING_KEY));
    expect(until - before).toBeGreaterThanOrEqual(15 * 60 * 1000 - 50);
    expect(until - before).toBeLessThanOrEqual(15 * 60 * 1000 + 1000);
    cleanup();
    // A reload within the window starts without listening items.
    play([listenType, chooseTarget]);
    expect(screen.getByRole("progressbar").getAttribute("aria-valuemax")).toBe("1");
  });

  it("brings listening items back once the 15 minutes are over", () => {
    localStorage.setItem(SKIP_LISTENING_KEY, String(Date.now() - 1));
    play([listenType, chooseTarget]);
    expect(screen.getByRole("heading", { level: 1, name: "Type what you hear" })).toBeTruthy();
  });
});

describe("LessonPlayer: match_pairs", () => {
  const tile = (text: string) => screen.getByText(text, { selector: "[data-text]" }).closest("button")!;

  it("gives instant feedback per tap and sends the whole tap log with the wrong-tap count", async () => {
    play([matchPairs]);
    // Left tiles are keys 1–2, right tiles 3–4. 1 + 3 = Nĩ wega + Are you well?: wrong.
    key("1");
    expect(tile("Nĩ wega").getAttribute("aria-pressed")).toBe("true");
    key("3");
    expect(tile("Nĩ wega").getAttribute("data-state")).toBe("wrong");
    expect(tile("Are you well?").getAttribute("data-state")).toBe("wrong");
    expect(screen.getAllByText("Not this one")).toHaveLength(2);
    expect(tile("Nĩ wega").className).toMatch(/shake/);
    expect(screen.getByText(/don't match\. Try again\./).getAttribute("aria-live")).toBe("polite");
    expect(check().hasAttribute("disabled")).toBe(true);

    key("1");
    key("4");
    expect(tile("Nĩ wega").getAttribute("data-state")).toBe("matched");
    expect(tile("thank you").getAttribute("data-state")).toBe("matched");
    expect(tile("Nĩ wega").hasAttribute("disabled")).toBe(true);
    expect(screen.getAllByText("Correct")).toHaveLength(2);
    expect(screen.queryByText("Not this one")).toBeNull();

    key("2");
    key("3");
    grade = () => result({ verdict: "correct", hints_used: 1 });
    expect(check().hasAttribute("disabled")).toBe(false);
    key("Enter");
    await waitFor(() => expect(attempts).toHaveLength(1));
    expect(attempts[0]?.body).toMatchObject({
      answer: {
        taps: [
          ["a1", "b1"],
          ["a1", "b2"],
          ["a2", "b1"],
        ],
      },
      hints_used: 1,
    });
    await waitFor(() => expect(status().textContent).toContain("Wega mũno!"));
  });

  it("keeps keyboard focus when a pair is matched (M7-01): next open tile, then Check", async () => {
    play([matchPairs]);
    const tap = (text: string) => {
      tile(text).focus();
      act(() => void fireEvent.click(tile(text)));
    };
    tap("Nĩ wega");
    tap("thank you");
    expect(tile("thank you").hasAttribute("disabled")).toBe(true);
    expect(document.activeElement).toBe(tile("Wĩ mwega?"));
    tap("Wĩ mwega?");
    tap("Are you well?");
    expect(document.activeElement).toBe(check());
  });

  it("trusts the server: an incorrect verdict shows the sheet and re-queues the item", async () => {
    play([matchPairs, chooseTarget]);
    key("1");
    key("4");
    key("2");
    key("3");
    grade = () => result({ verdict: "incorrect", correct_answer: "Nĩ wega = thank you; Wĩ mwega? = Are you well?" });
    key("Enter");
    await waitFor(() => expect(status().textContent).toContain("Not quite"));
    expect(status().textContent).toContain("Correct pairs:");
    expect(status().textContent).toContain("It'll come back later in this lesson.");
  });
});

describe("LessonPlayer: resume (owner decision 2026-11-23)", () => {
  it("starts after the items the server says are done, and the progress bar counts them", async () => {
    const payload = { ...lesson([chooseMeaning, chooseTarget, matchPairs]), resume: { done_item_ids: [chooseMeaning.id, chooseTarget.id] } };
    render(<LessonPlayer source={lessonSource(payload)} />);
    await waitFor(() => expect(screen.getByRole("progressbar", { name: "Lesson progress" }).getAttribute("aria-valuenow")).toBe("2"));
    expect(screen.getByRole("progressbar", { name: "Lesson progress" }).getAttribute("aria-valuemax")).toBe("3");
    expect(screen.getByText("Picking up where you left off: 2 of 3 done.")).toBeTruthy();
    expect(document.querySelector("main")?.getAttribute("data-item-id")).toBe(matchPairs.id);
  });

  it("a fresh run shows no resume note", () => {
    play([chooseMeaning, chooseTarget]);
    expect(screen.queryByText(/Picking up where you left off/)).toBeNull();
  });
});

describe("LessonPlayer: complete", () => {
  it("posts the lesson summary and goes to the done screen", async () => {
    play([chooseTarget]);
    key("1");
    key("Enter");
    await waitFor(() => expect(status()).toBeTruthy());
    key("Enter");
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/lesson/ki.u01.l01/done"));
    const call = vi.mocked(fetch).mock.calls.find(([u]) => String(u).endsWith("/complete"));
    const body = JSON.parse(String(call?.[1]?.body)) as Record<string, unknown>;
    expect(Object.keys(body).sort()).toEqual(["duration_ms", "lesson_session_id"]);
    expect(body.lesson_session_id).toBe("session-token-ki");
    expect(body.duration_ms).toBeGreaterThanOrEqual(0);
    expect(JSON.parse(sessionStorage.getItem("tamka.lessonResult.ki.u01.l01") ?? "{}").result.xp).toBe(12);
  });

  it("surfaces invalid_lesson_session with Try again", async () => {
    const ok = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation(async (url, init) =>
      String(url).endsWith("/complete")
        ? new Response(JSON.stringify({ error: { code: "invalid_lesson_session", message: "This lesson session has expired." } }), { status: 400 })
        : ok(url, init),
    );
    play([chooseTarget]);
    key("1");
    key("Enter");
    await waitFor(() => expect(status()).toBeTruthy());
    key("Enter");
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("This lesson session has expired."));
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("has no axe violations while answering and in feedback (structure, names, roles)", async () => {
    const { container } = play([chooseMeaning]);
    const run = async () => (await axe.run(container, { rules: { "color-contrast": { enabled: false } } })).violations.map((v) => v.id);
    expect(await run()).toEqual([]);
    key("2");
    key("Enter");
    await waitFor(() => expect(status()).toBeTruthy());
    expect(await run()).toEqual([]);
  });
});
