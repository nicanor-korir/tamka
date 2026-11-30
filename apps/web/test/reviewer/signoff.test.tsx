/**
 * R-14 lead lesson sign-off: the helpers (request body, confirm and result text, filters) and the
 * one-screen flow (keep by default, drop with a reason and note, confirm, one request, result
 * announced; a stale lesson says so). Items come from the reviewer fixtures (test data).
 */
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LessonSignoff } from "@/app/reviewer/lessons/LessonSignoff";
import { signoffLang } from "@/app/reviewer/ReviewerDesk";
import {
  confirmText,
  lessonsHref,
  missingReasons,
  outcomeText,
  pendingUnits,
  resultText,
  signedLabel,
  signoffBody,
  type SignoffItem,
  type SignoffLesson,
  type SignoffOut,
} from "@/lib/trust/signoff";
import { ITEMS } from "./fixtures";

function entry(type: keyof typeof ITEMS, over: Partial<SignoffItem> = {}): SignoffItem {
  const item = ITEMS[type]!;
  return {
    item,
    position: 1,
    task_id: `t-${item.id}`,
    task_kind: "new_content",
    decided_by_you: false,
    approvals: 0,
    approvals_needed: 2,
    reports: 0,
    words: [{ id: "sw.x", text: "[word]", gloss_en: "a placeholder", trust: "verified", task_id: null }],
    ...over,
  };
}

const LESSON: SignoffLesson = {
  id: "sw.u02.l02",
  title: "[lesson]",
  position: 2,
  unit_id: "sw.u02",
  unit_title: "[unit]",
  unit_position: 2,
  lang: "sw",
  title_lang: "sw",
  etag: "e1",
  items: [
    entry("choose_meaning"),
    entry("choose_target", { words: [{ id: "sw.y", text: "[pending word]", gloss_en: "x", trust: "pending_review", task_id: "wt1" }] }),
    entry("listen_type"),
    entry("match_pairs", { task_id: null, item: { ...ITEMS.match_pairs!, trust: "verified" } }),
  ],
};

const OUT: SignoffOut = {
  lesson_id: LESSON.id,
  etag: "e1",
  verified: 2,
  approved: 0,
  rejected: 1,
  unchanged: 0,
  blocked: 1,
  results: [
    { item_id: ITEMS.choose_meaning!.id, outcome: "rejected", trust: "rejected", approvals: 0, approvals_needed: 2, blocked_by: [] },
    { item_id: ITEMS.choose_target!.id, outcome: "verified", trust: "verified", approvals: 2, approvals_needed: 2, blocked_by: [{ lexeme_id: "sw.y", text: "[pending word]", trust: "pending_review" }] },
    { item_id: ITEMS.listen_type!.id, outcome: "verified", trust: "verified", approvals: 2, approvals_needed: 2, blocked_by: [] },
  ],
};

describe("sign-off helpers", () => {
  it("builds the request: kept items approved, dropped ones rejected with a trimmed note", () => {
    const body = signoffBody(LESSON, { [ITEMS.choose_meaning!.id]: { kind: "drop", reasons: ["unnatural"], note: "  [note] " } });
    expect(body).toEqual({
      etag: "e1",
      approve: [ITEMS.choose_target!.id, ITEMS.listen_type!.id],
      reject: [{ item_id: ITEMS.choose_meaning!.id, reasons: ["unnatural"], note: "[note]" }],
    });
    expect(missingReasons(body)).toEqual([]);
    const noReason = signoffBody(LESSON, { [ITEMS.choose_meaning!.id]: { kind: "drop", reasons: [], note: "" } });
    expect(noReason.reject[0]).toEqual({ item_id: ITEMS.choose_meaning!.id, reasons: [] });
    expect(missingReasons(noReason)).toEqual([ITEMS.choose_meaning!.id]);
  });

  it("items decided before or with no task aren't sent", () => {
    const lesson = { ...LESSON, items: [entry("choose_meaning", { decided_by_you: true }), entry("listen_type", { task_id: null })] };
    expect(signoffBody(lesson, {})).toEqual({ etag: "e1", approve: [], reject: [] });
  });

  it("says what will happen and what did", () => {
    expect(confirmText({ etag: "e", approve: ["a", "b"], reject: [{ item_id: "c", reasons: ["audio"] }] })).toMatch(/^2 items approved with your signature, 1 item rejected\. Each item is recorded as its own decision by you/);
    expect(resultText(OUT)).toBe("Lesson signed: 2 items verified, 1 item rejected. 1 item stays out of lessons until its word is verified.");
    expect(resultText({ ...OUT, verified: 0, rejected: 0, blocked: 0, unchanged: 3 })).toBe("Lesson signed: 3 items already decided.");
    expect(outcomeText(OUT.results[1]!)).toBe("Verified, but blocked by word [pending word]: learners see it once that word is verified");
    expect(outcomeText(OUT.results[0]!)).toBe("Rejected");
    expect(signedLabel(12, 70)).toBe("12 of 70 lessons signed");
  });

  it("filters and links", () => {
    expect(lessonsHref("kln-nandi", true)).toBe("/reviewer/lessons?lang=kln-nandi&show=pending");
    expect(lessonsHref("", false)).toBe("/reviewer/lessons");
    const l = (id: string, pending: number) => ({ id, position: 1, title: id, items: 3, pending, verified: 3 - pending, rejected: 0, signed: pending === 0 });
    const units = [
      { id: "u1", position: 1, title: "u1", lessons: [l("a", 0), l("b", 2)] },
      { id: "u2", position: 2, title: "u2", lessons: [l("c", 0)] },
    ];
    expect(pendingUnits(units).map((u) => [u.id, u.lessons.map((x) => x.id)])).toEqual([["u1", ["b"]]]);
    expect(signoffLang(["sw"], "sw")).toBe("sw");
    expect(signoffLang(["sw"], "ki")).toBeNull();
    expect(signoffLang(["kln-nandi", "sw"], "")).toBe("kln-nandi");
    expect(signoffLang([], "")).toBeNull();
  });
});

let calls: Array<{ url: string; body: Record<string, unknown> }> = [];
let reply: () => Response;

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  calls = [];
  reply = () => new Response(JSON.stringify(OUT), { status: 200 });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, body: JSON.parse(String(init.body ?? "{}")) as Record<string, unknown> });
      return reply();
    }),
  );
  vi.stubGlobal(
    "Audio",
    class {
      src = "";
      play() {
        return Promise.resolve();
      }
      pause() {}
    },
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const card = (n: number) => screen.getByRole("article", { name: new RegExp(`^Item ${n} of 4`) });

describe("LessonSignoff", () => {
  it("shows every item with its words and trust; waiting items are kept by default", async () => {
    const { container } = render(<LessonSignoff lesson={LESSON} backHref="/reviewer/lessons?lang=sw" />);
    expect(screen.getAllByRole("article")).toHaveLength(4);
    expect((within(card(1)).getByRole("radio", { name: "Keep" }) as HTMLInputElement).checked).toBe(true);
    expect(card(2).querySelector('[data-word-trust="pending_review"]')?.textContent).toContain("Pending review");
    expect(within(card(2)).getByRole("link", { name: "Review the word [pending word]" }).getAttribute("href")).toBe("/reviewer?lang=sw&task=wt1");
    expect(within(card(1)).getByRole("link", { name: "Fix it on the desk" }).getAttribute("href")).toBe(`/reviewer?lang=sw&task=t-${ITEMS.choose_meaning!.id}`);
    expect(within(card(4)).queryByRole("radio")).toBeNull(); // verified: nothing to decide
    expect(screen.getByRole("button", { name: "Approve lesson (3 items)" })).toBeTruthy();
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });

  it("drop needs a reason, then confirm sends one request and announces the result", async () => {
    render(<LessonSignoff lesson={LESSON} backHref="/reviewer/lessons?lang=sw" />);
    act(() => within(card(1)).getByRole("radio", { name: "Drop" }).click());
    expect(screen.getByRole("button", { name: "Approve lesson (2 items)" })).toBeTruthy();
    act(() => screen.getByRole("button", { name: "Approve lesson (2 items)" }).click());
    expect(screen.getByText("Choose why you're dropping item 1 before approving the lesson.")).toBeTruthy();
    expect(calls).toHaveLength(0);
    act(() => within(card(1)).getByRole("checkbox", { name: "Unnatural" }).click());
    fireEvent.change(within(card(1)).getByLabelText("Note for other reviewers (optional)"), { target: { value: "[note]" } });
    act(() => screen.getByRole("button", { name: "Approve lesson (2 items)" }).click());
    expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Sign off this lesson?" }));
    expect(screen.getByText(/^2 items approved with your signature, 1 item rejected\./)).toBeTruthy();
    expect(calls).toHaveLength(0);
    await act(async () => screen.getByRole("button", { name: "Yes, sign off" }).click());
    expect(calls).toHaveLength(1);
    expect(calls[0]!.url).toBe("/api/v1/reviewer/lessons/sw.u02.l02/signoff");
    expect(calls[0]!.body).toEqual({
      etag: "e1",
      approve: [ITEMS.choose_target!.id, ITEMS.listen_type!.id],
      reject: [{ item_id: ITEMS.choose_meaning!.id, reasons: ["unnatural"], note: "[note]" }],
    });
    expect(screen.getByRole("status").textContent).toContain("Lesson signed: 2 items verified, 1 item rejected.");
    expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Lesson signed" }));
    expect(within(card(2)).getByText(/blocked by word \[pending word\]/)).toBeTruthy();
  });

  it("a stale lesson: nothing saved, reload offered", async () => {
    reply = () => new Response(JSON.stringify({ error: { code: "stale_lesson", message: "This lesson changed since you opened it. Reload it and check it again; nothing was saved." } }), { status: 409 });
    render(<LessonSignoff lesson={LESSON} backHref="/reviewer/lessons?lang=sw" />);
    act(() => screen.getByRole("button", { name: "Approve lesson (3 items)" }).click());
    await act(async () => screen.getByRole("button", { name: "Yes, sign off" }).click());
    expect(screen.getByRole("status").textContent).toContain("This lesson changed since you opened it. Nothing was saved.");
    expect(screen.getByRole("link", { name: "Reload the lesson" }).getAttribute("href")).toBe("/reviewer/lessons/sw.u02.l02");
    expect(screen.getByRole("button", { name: "Approve lesson (3 items)" })).toBeTruthy();
  });
});
