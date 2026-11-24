import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LexemeTaskCard, wordCorrection, wordDraftFrom } from "@/app/reviewer/LexemeTaskCard";
import { ReviewerDesk, decisionMessage, queueCardText } from "@/app/reviewer/ReviewerDesk";
import type { DecisionIn } from "@/lib/trust/types";
import { detail, lexemeDetail, summary } from "./fixtures";

let onDecide: ReturnType<typeof vi.fn<(body: DecisionIn) => void>>;
beforeEach(() => {
  onDecide = vi.fn<(body: DecisionIn) => void>();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const key = (k: string, target: Element | Window = window) => act(() => void fireEvent.keyDown(target, { key: k }));
const toggle = () => screen.getByRole("button", { name: "Correct the word" });
const type = (label: string, value: string) => act(() => void fireEvent.change(screen.getByLabelText(label), { target: { value } }));

describe("LexemeTaskCard: the word", () => {
  it("shows the word (lang-tagged), meaning, details, provenance and the items that use it", () => {
    render(<LexemeTaskCard detail={lexemeDetail()} busy={false} onDecide={onDecide} />);
    expect(screen.getByRole("heading", { level: 2, name: "Is this Kiswahili word right?" })).toBeTruthy();
    expect(screen.getByText("Asante", { selector: "p" }).getAttribute("lang")).toBe("sw");
    expect(screen.getByText("thank you", { selector: "p" })).toBeTruthy();
    expect(screen.getByText("Interjection", { selector: "dd" })).toBeTruthy();
    expect(screen.getByText("Fine anywhere", { selector: "dd" })).toBeTruthy();
    expect(screen.getByText("Word")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Pending review: what does this mean?" })).toBeTruthy();
    const where = screen.getByRole("heading", { name: "Where it came from" }).parentElement!;
    expect(within(where).getByText("Starter-kit draft, written with AI assistance. Not yet checked by a speaker.")).toBeTruthy();
    expect(within(where).getByText("Source: seed-kit")).toBeTruthy();
    const used = screen.getByRole("heading", { name: "Used in 2 lesson items" }).parentElement!;
    expect(within(used).getAllByRole("listitem")).toHaveLength(2);
    expect(within(used).getByText("Learners don't get these items until this word is verified.")).toBeTruthy();
    expect(screen.getByRole("progressbar", { name: "Approvals: 0 of 2" })).toBeTruthy();
  });

  it("a suggested word says so; an owner-seeded one needs one approval", () => {
    const suggested = lexemeDetail({ task: summary({ kind: "new_lexeme", item_id: null, item_type: null }) }, { sources: ["contributor"], origin: "person", suggested: true, text: "[new word]" });
    const { unmount } = render(<LexemeTaskCard detail={{ ...suggested, used_by: [] }} busy={false} onDecide={onDecide} />);
    expect(screen.getByText("Suggested Kiswahili word")).toBeTruthy();
    expect(screen.getByText(/^Suggested by a reviewer in the app\./)).toBeTruthy();
    expect(screen.getByText("No lesson uses this word yet.")).toBeTruthy();
    unmount();
    render(<LexemeTaskCard detail={lexemeDetail({ task: { ...lexemeDetail().task, approvals_needed: 1 } })} busy={false} onDecide={onDecide} />);
    expect(screen.getByText(/owner-seeded words need one/)).toBeTruthy();
  });

  it("P3: an AI candidate word shows its model, topic, confidence and batch", () => {
    const provenance = { source: "ai-candidate", model: "claude-haiku-5-5", topic: "greetings", run_id: "2026-11-24T1200Z-abc123", confidence: 0.8 };
    const d = lexemeDetail({ provenance }, { sources: ["ai-candidate"], origin: "ai_generated", text: "[candidate]" });
    render(<LexemeTaskCard detail={d} busy={false} onDecide={onDecide} />);
    const where = screen.getByRole("heading", { name: "Where it came from" }).parentElement!;
    expect(within(where).getByText(/^Proposed by an AI model, which can invent words\./)).toBeTruthy();
    expect(within(where).getByText("claude-haiku-5-5", { selector: "dd" })).toBeTruthy();
    expect(within(where).getByText("Greetings", { selector: "dd" })).toBeTruthy();
    expect(within(where).getByText("80%", { selector: "dd" })).toBeTruthy();
    expect(within(where).getByText("2026-11-24T1200Z-abc123", { selector: "dd" })).toBeTruthy();
    expect(within(where).getByText("Source: ai-candidate")).toBeTruthy();
    expect(where.querySelector("[data-needs-lead]")).toBeNull();
  });

  it("P3: a Nandi candidate says a lead must approve it", () => {
    const provenance = { source: "ai-candidate", model: "claude-haiku-5-5", topic: "family", run_id: "r", confidence: null, needs_lead: true };
    const nandi = lexemeDetail({ provenance, task: { ...lexemeDetail().task, lang: "kln-nandi" } }, { lang: "kln-nandi", sources: ["ai-candidate"], needs_lead: true });
    const { unmount } = render(<LexemeTaskCard detail={nandi} busy={false} onDecide={onDecide} />);
    expect(screen.getByText("An AI-proposed Nandi word also needs a lead reviewer's approval before learners see it.")).toBeTruthy();
    expect(screen.getByText("Not given", { selector: "dd" })).toBeTruthy();
    unmount();
    render(<LexemeTaskCard detail={nandi} busy={false} onDecide={onDecide} lead />);
    expect(screen.getByText("Only a lead reviewer's approval can verify an AI-proposed Nandi word. You're a lead for Nandi.")).toBeTruthy();
  });

  it("has no axe violations, with the correction open and as a lead", async () => {
    const { container } = render(<LexemeTaskCard detail={lexemeDetail()} busy={false} onDecide={onDecide} lead />);
    let results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
    act(() => toggle().click());
    results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});

describe("LexemeTaskCard: decisions and keys (same as items)", () => {
  it("A approves with the dialect, S skips; nothing fires while typing or busy", () => {
    const { rerender } = render(<LexemeTaskCard detail={lexemeDetail()} busy={false} onDecide={onDecide} />);
    key("a");
    expect(onDecide).toHaveBeenLastCalledWith({ decision: "approve", dialect: "standard", reasons: [] });
    key("s");
    expect(onDecide).toHaveBeenLastCalledWith({ decision: "skip", dialect: "standard", reasons: [] });
    act(() => toggle().click());
    key("a", screen.getByLabelText("Word or phrase"));
    expect(onDecide).toHaveBeenCalledTimes(2);
    rerender(<LexemeTaskCard detail={lexemeDetail()} busy onDecide={onDecide} />);
    key("a");
    expect(onDecide).toHaveBeenCalledTimes(2);
  });

  it("R needs a reason first (no audio or agreement/grammar reason for words)", () => {
    render(<LexemeTaskCard detail={lexemeDetail()} busy={false} onDecide={onDecide} />);
    expect(screen.queryByRole("checkbox", { name: "Audio" })).toBeNull();
    expect(screen.queryByRole("checkbox", { name: "Agreement / grammar" })).toBeNull();
    key("r");
    expect(onDecide).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toBe("Choose at least one reason before rejecting.");
    act(() => screen.getByRole("checkbox", { name: "Spelling" }).click());
    key("r");
    expect(onDecide).toHaveBeenLastCalledWith({ decision: "reject", dialect: "standard", reasons: ["spelling"] });
  });

  it("P3: every word card offers the owner's five word reasons first", () => {
    render(<LexemeTaskCard detail={lexemeDetail()} busy={false} onDecide={onDecide} />);
    const reasons = screen.getByRole("group", { name: "If rejecting, why?" });
    expect(within(reasons).getAllByRole("checkbox").map((c) => c.parentElement?.textContent)).toEqual([
      "Made-up word",
      "Wrong meaning",
      "Wrong dialect",
      "Another language",
      "Spelling",
      "Unnatural",
      "Offensive",
    ]);
    act(() => screen.getByRole("checkbox", { name: "Made-up word" }).click());
    act(() => screen.getByRole("checkbox", { name: "Another language" }).click());
    key("r");
    expect(onDecide).toHaveBeenLastCalledWith({ decision: "reject", dialect: "standard", reasons: ["made_up_word", "other_language_leak"] });
  });

  it("E saves a correction with only the changed fields, NFC; notes alone aren't a correction", () => {
    render(<LexemeTaskCard detail={lexemeDetail()} busy={false} onDecide={onDecide} />);
    expect(screen.getByRole("button", { name: "Save correction" }).hasAttribute("disabled")).toBe(true);
    key("e");
    expect(onDecide).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toMatch(/^Change the word/);
    type("Notes for reviewers", "only a note");
    expect(screen.getByRole("button", { name: "Save correction" }).hasAttribute("disabled")).toBe(true);
    type("What it means (English)", "thank you [corrected]".normalize("NFD"));
    act(() => screen.getByRole("radio", { name: "Casual, among friends" }).click());
    key("e");
    expect(onDecide).toHaveBeenLastCalledWith({
      decision: "edit",
      dialect: "standard",
      reasons: [],
      correction: { gloss_en: "thank you [corrected]", register: "informal", notes: "only a note" },
    });
  });

  it("wordCorrection: empty word or meaning is refused; clearing pos sends null", () => {
    const lx = lexemeDetail().lexeme;
    const d = wordDraftFrom(lx);
    expect(wordCorrection(lx, d)).toEqual({ ok: true, correction: null });
    expect(wordCorrection(lx, { ...d, text: "  " })).toEqual({ ok: false, error: "The word can't be empty." });
    expect(wordCorrection(lx, { ...d, gloss_en: "" })).toEqual({ ok: false, error: "The meaning can't be empty." });
    expect(wordCorrection(lx, { ...d, pos: "" })).toEqual({ ok: true, correction: { pos: null } });
    const nfd = "Ĩ".normalize("NFD");
    expect(wordCorrection(lx, { ...d, text: ` ${nfd}  x ` })).toEqual({ ok: true, correction: { text: "Ĩ x" } });
  });
});

describe("ReviewerDesk with word tasks", () => {
  const word = lexemeDetail();
  const item = detail("choose_meaning");
  const calls: string[] = [];

  beforeEach(() => {
    document.cookie = "tamka_csrf=tok123";
    calls.length = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        calls.push(url);
        if (url.startsWith("/api/v1/reviewer/queue")) return new Response(JSON.stringify({ tasks: [word.task], languages: { sw: ["standard"] } }), { status: 200 });
        if (url === "/api/v1/reviewer/tasks/task-word") return new Response(JSON.stringify(word), { status: 200 });
        return new Response("{}", { status: 404 });
      }),
    );
  });

  it("queue card for a word, the word card, a kind filter and a Suggest a word link", async () => {
    render(<ReviewerDesk queue={{ tasks: [item.task, word.task], languages: { sw: ["standard"] } }} lang="" task={word} />);
    expect(document.querySelector("article")?.getAttribute("data-lexeme-id")).toBe("sw.asante");
    const nav = screen.getByRole("navigation", { name: "Queue" });
    const cards = within(nav).getAllByRole("button");
    expect(within(cards[1]!).getByText("thank you · Lexicon word")).toBeTruthy();
    expect(cards[1]!.getAttribute("data-lexeme-id")).toBe("sw.asante");
    expect(screen.getByRole("link", { name: "Suggest a word" }).getAttribute("href")).toBe("/reviewer/suggest");

    await act(async () => void fireEvent.change(screen.getByLabelText("Show"), { target: { value: "lexeme" } }));
    await waitFor(() => expect(calls).toContain("/api/v1/reviewer/queue?limit=50&kind=lexeme"));
  });

  it("queue text and decision messages for words", () => {
    expect(queueCardText(word.task).subtitle).toBe("thank you · Lexicon word");
    expect(queueCardText({ ...word.task, kind: "new_lexeme" }).subtitle).toBe("thank you · Suggested word");
    const out = { target: "lexeme" as const, task_status: "resolved", item_trust: "verified", item_revision: 1, approvals: 2, approvals_needed: 2 };
    expect(decisionMessage("approve", out)).toMatch(/^Approved\. The word is verified now/);
    expect(decisionMessage("approve", { ...out, task_status: "open", item_trust: "pending_review", approvals: 1 })).toBe(
      "Approved: 1 of 2 approvals. Another reviewer checks the word next.",
    );
    expect(decisionMessage("reject", out)).toBe("Rejected. Learners won't see this word, or any lesson item that uses it.");
  });
});
