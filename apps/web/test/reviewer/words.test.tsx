/**
 * R-10 word review: the helpers (query, labels, what approving does, outcomes, corrections) and the
 * keyboard flow (A approve, E correct, R then 1 to 4 reject, S skip, J / K move; one request per
 * keypress; the result is announced and focus moves to the next word). Placeholder words in
 * brackets are test data, not language content.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { WordReview, locate, nextUndecided } from "@/app/reviewer/words/WordReview";
import type { Queue, TaskSummary, WordInfo } from "@/lib/trust/types";
import {
  approveEffect,
  topicLabel,
  wordEditCorrection,
  wordOutcome,
  wordProgress,
  wordQueryFrom,
  wordQueueParams,
  wordReviewHref,
  type WordQuery,
} from "@/lib/trust/words";

function wordTask(n: number, over: Partial<TaskSummary> = {}, word: Partial<WordInfo> = {}): TaskSummary {
  return {
    id: `w${n}`,
    kind: "lexeme",
    item_id: null,
    lexeme_id: `sw.r10_${n}`,
    lang: "sw",
    priority: 0,
    created_at: "2026-11-25T09:00:00Z",
    reports: 0,
    preview: `[word ${n}]`,
    item_type: null,
    approvals: 0,
    approvals_needed: 2,
    origin: "ai_generated",
    title: `[word ${n}]`,
    title_lang: "sw",
    subtitle_en: `a placeholder ${n}`,
    word: {
      revision: 1,
      pos: "noun",
      register: "neutral",
      dialect: "standard",
      gloss_sw: null,
      notes: null,
      trust: "pending_review",
      sources: ["ai-candidate"],
      source: "ai-candidate",
      topic: "food",
      suggested: false,
      needs_lead: false,
      used_by: 0,
      confidence: 0.4,
      run_id: "2026-11-24T1200Z-abc123",
      model: "claude-haiku-5-5",
      form_short: null,
      variants: [],
      audio_url: null,
      audio_source: null,
      ...word,
    },
    ...over,
  };
}

const QUERY: WordQuery = { lang: "sw", topic: "food", source: "", sort: "topic" };

function page(tasks: TaskSummary[], total = tasks.length, extra: Partial<Queue> = {}): Queue {
  return {
    tasks,
    languages: { sw: ["standard"], "kln-nandi": ["nandi"] },
    leads: [],
    total,
    offset: 0,
    counts: { items: 4, words: total },
    facets: { topics: [{ value: "food", count: total }, { value: "none", count: 1 }], sources: [{ value: "ai-candidate", count: total }] },
    ...extra,
  };
}

const calls: Array<{ url: string; method: string; body?: Record<string, unknown> }> = [];
let queueReply: (url: string) => Queue;

const reply = (body: Record<string, unknown>) => {
  switch (body.decision) {
    case "approve":
      return { target: "lexeme", task_status: "open", item_trust: "pending_review", item_revision: 1, approvals: 1, approvals_needed: 2 };
    case "edit":
      return { target: "lexeme", task_status: "open", item_trust: "pending_review", item_revision: 2, approvals: 1, approvals_needed: 2, new_task_id: "w-new" };
    case "reject":
      return { target: "lexeme", task_status: "resolved", item_trust: "rejected", item_revision: 1, approvals: 0, approvals_needed: 2 };
    default:
      return { target: "lexeme", task_status: "open", item_trust: "pending_review", item_revision: 1, approvals: 0, approvals_needed: 2 };
  }
};

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  calls.length = 0;
  queueReply = () => page([]);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const body = init.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : undefined;
      calls.push({ url, method: init.method ?? "GET", body });
      if (url.includes("/decision")) return new Response(JSON.stringify(reply(body ?? {})), { status: 200 });
      if (url.startsWith("/api/v1/reviewer/queue")) return new Response(JSON.stringify(queueReply(url)), { status: 200 });
      return new Response("{}", { status: 404 });
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const key = (k: string, init: KeyboardEventInit = {}) => act(() => void fireEvent.keyDown(window, { key: k, ...init }));
const decisions = () => calls.filter((c) => c.url.includes("/decision"));
const heading = () => screen.getByRole("heading", { level: 2, name: /^Kiswahili word, / });
const status = () => document.querySelector("[data-word-status]")!;

describe("word review helpers", () => {
  it("query, API params and the page URL", () => {
    expect(wordQueryFrom({ topic: "food", source: "hollis1909", sort: "oldest" }, "kln-nandi")).toEqual({ lang: "kln-nandi", topic: "food", source: "hollis1909", sort: "oldest" });
    expect(wordQueryFrom({ topic: "Bad Topic!", source: "nope" }, "sw")).toEqual({ lang: "sw", topic: "", source: "", sort: "topic" });
    expect(wordQueueParams(QUERY).toString()).toBe("kind=lexeme&sort=topic&limit=50&lang=sw&topic=food");
    expect(wordQueueParams({ ...QUERY, source: "ai-candidate" }, 12, 20).toString()).toBe("kind=lexeme&sort=topic&limit=20&lang=sw&topic=food&source=ai-candidate&offset=12");
    expect(wordReviewHref(QUERY)).toBe("/reviewer/words?lang=sw&topic=food");
    expect(wordReviewHref({ ...QUERY, topic: "", sort: "oldest" })).toBe("/reviewer/words?lang=sw&sort=oldest");
    expect([topicLabel("food"), topicLabel("none"), topicLabel(null), topicLabel("custom_topic")]).toEqual(["Food", "No topic", "No topic", "Custom topic"]);
    expect(wordProgress(12, 30, "Food")).toBe("12 of 30 in Food");
  });

  it("says what approving does, under the rules", () => {
    const fresh = { approvals: 0, approvals_needed: 2 };
    expect(approveEffect(fresh, { needs_lead: false }, true)).toMatch(/counts as two and verifies the word/);
    expect(approveEffect(fresh, { needs_lead: false }, false)).toBe("Your approval is the first of two; another reviewer confirms it.");
    expect(approveEffect({ approvals: 1, approvals_needed: 2 }, { needs_lead: false }, false)).toBe("Your approval verifies the word.");
    expect(approveEffect(fresh, { needs_lead: true }, false)).toBe("Your approval is the first of two; a lead must confirm.");
    expect(approveEffect({ approvals: 1, approvals_needed: 2 }, { needs_lead: true }, false)).toMatch(/makes two, but a lead must confirm/);
    expect(approveEffect({ approvals: 0, approvals_needed: 1 }, { needs_lead: false }, false)).toBe("Your approval verifies the word.");
  });

  it("outcomes in words", () => {
    const base = { target: "lexeme" as const, item_revision: 1, approvals_needed: 2 };
    expect(wordOutcome("[x]", { decision: "approve", reasons: [] }, { ...base, task_status: "resolved", item_trust: "verified", approvals: 2 }, false)).toBe("Approved “[x]”. It's verified now.");
    expect(wordOutcome("[x]", { decision: "approve", reasons: [] }, { ...base, task_status: "open", item_trust: "pending_review", approvals: 1 }, false)).toBe(
      "Approved “[x]”: 1 of 2 approvals. Another reviewer checks it next.",
    );
    expect(wordOutcome("[x]", { decision: "approve", reasons: [] }, { ...base, task_status: "open", item_trust: "pending_review", approvals: 2 }, true)).toBe(
      "Approved “[x]”: 2 of 2, and a lead must confirm it.",
    );
    expect(wordOutcome("[x]", { decision: "reject", reasons: ["made_up_word"] }, { ...base, task_status: "resolved", item_trust: "rejected", approvals: 0 }, false, "Not a real word")).toBe(
      "Rejected “[x]”: not a real word. Learners won't see it.",
    );
    expect(wordOutcome("[x]", { decision: "edit", reasons: [] }, { ...base, task_status: "resolved", item_trust: "verified", approvals: 2, item_revision: 2 }, false)).toBe(
      "Corrected “[x]” (revision 2). It's verified now.",
    );
  });

  it("a correction sends only what changed, NFC and trimmed", () => {
    const before = { text: "[word]", gloss_en: "a placeholder", pos: "noun" };
    const nfd = "[wõrd]"; // o + combining tilde
    expect(wordEditCorrection(before, { text: `  ${nfd} `, gloss_en: "a placeholder", pos: "noun" })).toEqual({ ok: true, correction: { text: "[wõrd]" } });
    expect(wordEditCorrection(before, { text: "[word]", gloss_en: " a  better gloss ", pos: "" })).toEqual({ ok: true, correction: { gloss_en: "a better gloss", pos: null } });
    expect(wordEditCorrection(before, { text: "[word]", gloss_en: "a placeholder", pos: "noun" })).toMatchObject({ ok: false });
    expect(wordEditCorrection(before, { text: " ", gloss_en: "x", pos: "noun" })).toEqual({ ok: false, error: "The word can't be empty." });
  });

  it("the cursor: the next undecided word, wrapping only once every page is here", () => {
    const e = (id: string, decided = false) => ({ task: wordTask(Number(id.slice(1))), ...(decided ? { outcome: { decision: "approve" as const, message: "" } } : {}) });
    const list = [e("w1"), e("w2", true), e("w3")];
    expect(nextUndecided(list, 0)).toBe(2);
    expect(nextUndecided(list, 2)).toBe(0);
    expect(nextUndecided(list, 2, false)).toBe(-1);
    expect(locate(list, { after: "w3" }, false)).toBe(3); // the next page
    expect(locate(list, { after: "w3" }, true)).toBe(0);
    expect(locate(list, { at: "w2" }, true)).toBe(1);
    expect(locate([e("w1", true), e("w2")], { start: true }, true)).toBe(1);
  });
});

describe("WordReview", () => {
  it("shows a word with its facts, the filters with counts, and where you are", () => {
    render(<WordReview initial={page([wordTask(1), wordTask(2), wordTask(3)])} query={QUERY} />);
    expect(screen.getByRole("heading", { level: 1, name: "Word review" })).toBeTruthy();
    const h = heading();
    expect(h.textContent).toBe("Kiswahili word, 1 of 3 in Food: [word 1]");
    expect(within(h).getByText("[word 1]").getAttribute("lang")).toBe("sw");
    const card = h.closest("article")!;
    expect(within(card).getByText("a placeholder 1")).toBeTruthy();
    expect(within(card).getByText("Noun", { selector: "dd" })).toBeTruthy();
    expect(within(card).getByText("Food", { selector: "dd" })).toBeTruthy();
    expect(within(card).getByText("AI candidate", { selector: "dd" })).toBeTruthy();
    expect(within(card).getByText("40%", { selector: "dd" })).toBeTruthy();
    expect(within(card).getByText("2026-11-24T1200Z-abc123", { selector: "dd" })).toBeTruthy();
    expect(within(card).getByText("No clip yet")).toBeTruthy();
    expect(within(card).getByText("Your approval is the first of two; another reviewer confirms it.")).toBeTruthy();
    expect(document.querySelector("[data-word-progress]")!.textContent).toBe("1 of 3 in Food");
    const topic = screen.getByLabelText("Topic") as HTMLSelectElement;
    expect([...topic.options].map((o) => o.textContent)).toEqual(["All topics (4)", "Food (3)", "No topic (1)"]);
    expect(topic.value).toBe("food");
    const source = screen.getByLabelText("Source") as HTMLSelectElement;
    expect([...source.options].map((o) => o.textContent)).toEqual(["All sources (3)", "AI candidate (3)"]);
    expect(screen.getByRole("link", { name: "Back to the review queue" }).getAttribute("href")).toBe("/reviewer?lang=sw");
  });

  it("a Hollis word shows its short form and variants; a lead's approval verifies", () => {
    const hollis = wordTask(1, { lang: "kln-nandi", title_lang: "kln", origin: "person" }, { source: "hollis1909", sources: ["hollis1909"], confidence: null, run_id: null, model: null, form_short: "[short]", variants: ["[v1]", "[v2]"], topic: "body" });
    render(<WordReview initial={page([hollis], 1, { leads: ["kln-nandi"] })} query={{ lang: "kln-nandi", topic: "", source: "hollis1909", sort: "topic" }} />);
    const card = screen.getByRole("heading", { level: 2, name: /^Nandi word, / }).closest("article")!;
    expect(within(card).getByText("Hollis 1909", { selector: "dd" })).toBeTruthy();
    expect(within(card).getByText("[short]", { selector: "dd" }).getAttribute("lang")).toBe("kln");
    expect(within(card).getByText("Variants")).toBeTruthy();
    expect(within(card).getByText("[v1], [v2]", { selector: "dd" })).toBeTruthy();
    expect(within(card).queryByText("Model's confidence")).toBeNull();
    expect(within(card).getByText(/counts as two and verifies the word/)).toBeTruthy();
    expect(screen.getByText("Nandi lead")).toBeTruthy();
  });

  it("a non-lead on a word that needs a lead: first of two, a lead must confirm", () => {
    render(<WordReview initial={page([wordTask(1, { lang: "kln-nandi" }, { needs_lead: true })])} query={{ ...QUERY, lang: "kln-nandi", topic: "" }} />);
    expect(screen.getByText("Your approval is the first of two; a lead must confirm.")).toBeTruthy();
    expect(document.querySelector("[data-needs-lead]")).toBeTruthy();
  });

  it("keyboard only: approve (A), correct (E, Enter), reject (R then 1); each announced, focus on the next word", async () => {
    render(<WordReview initial={page([wordTask(1), wordTask(2), wordTask(3)])} query={QUERY} />);

    // A: one request, the result in the live region, focus on the next word's heading.
    key("a");
    await waitFor(() => expect(status().textContent).toBe("Approved “[word 1]”: 1 of 2 approvals. Another reviewer checks it next."));
    expect(decisions()).toHaveLength(1);
    expect(decisions()[0]).toMatchObject({ url: "/api/v1/reviewer/tasks/w1/decision", method: "POST", body: { decision: "approve", dialect: "standard", reasons: [] } });
    await waitFor(() => expect(document.activeElement).toBe(heading()));
    expect(heading().textContent).toContain("[word 2]");
    expect(document.querySelector("[data-word-progress]")!.textContent).toBe("2 of 3 in Food · 1 decided");
    expect(status().getAttribute("aria-live")).toBe("polite");

    // A held-down key decides nothing more.
    key("a", { repeat: true });
    expect(decisions()).toHaveLength(1);

    // E: the inline correction, focus in the word field; keys type there; Enter saves.
    key("e");
    const field = screen.getByLabelText("Word or phrase") as HTMLInputElement;
    await waitFor(() => expect(document.activeElement).toBe(field));
    expect(field.value).toBe("[word 2]");
    act(() => void fireEvent.keyDown(field, { key: "a" }));
    expect(decisions()).toHaveLength(1);
    act(() => void fireEvent.change(screen.getByLabelText("What it means (English)"), { target: { value: "  a better placeholder " } }));
    act(() => void fireEvent.submit(field.form!));
    await waitFor(() => expect(status().textContent).toBe("Corrected “[word 2]” (revision 2), with your approval: 1 of 2."));
    expect(decisions()[1]!.body).toEqual({ decision: "edit", dialect: "standard", reasons: [], correction: { gloss_en: "a better placeholder" } });
    await waitFor(() => expect(heading().textContent).toContain("[word 3]"));

    // R: the reason picker (focus on its first reason); 1 = not a real word.
    key("r");
    const picker = screen.getByRole("group", { name: "Why reject it? Press 1 to 4" });
    await waitFor(() => expect(document.activeElement).toBe(within(picker).getByRole("button", { name: /Not a real word/ })));
    expect(decisions()).toHaveLength(2);
    key("1");
    await waitFor(() => expect(status().textContent).toBe("Rejected “[word 3]”: not a real word. Learners won't see it."));
    expect(decisions()[2]!.body).toEqual({ decision: "reject", dialect: "standard", reasons: ["made_up_word"] });

    // Every word decided: "All done", focused; the list says what happened to each.
    const done = await screen.findByRole("heading", { level: 2, name: "All done in Food" });
    await waitFor(() => expect(document.activeElement).toBe(done));
    const list = screen.getByRole("navigation", { name: "Words in this list" });
    expect(within(list).getAllByRole("button").map((b) => b.getAttribute("data-outcome"))).toEqual(["approve", "edit", "reject"]);
    expect(within(list).getByText("Rejected")).toBeTruthy();
  });

  it("S skips; J and K move without deciding; Escape closes the reason picker", async () => {
    render(<WordReview initial={page([wordTask(1), wordTask(2), wordTask(3)])} query={QUERY} />);
    key("j");
    await waitFor(() => expect(document.activeElement).toBe(heading()));
    expect(heading().textContent).toContain("[word 2]");
    key("k");
    await waitFor(() => expect(heading().textContent).toContain("[word 1]"));
    expect(decisions()).toHaveLength(0);
    key("r");
    expect(screen.getByRole("group", { name: "Why reject it? Press 1 to 4" })).toBeTruthy();
    key("Escape");
    expect(screen.queryByRole("group", { name: "Why reject it? Press 1 to 4" })).toBeNull();
    key("s");
    await waitFor(() => expect(status().textContent).toBe("Skipped “[word 1]”. Another reviewer will see it."));
    expect(decisions()[0]!.body).toMatchObject({ decision: "skip" });
  });

  it("Escape returns focus to the button that opened the reason picker or the correction (M7-01)", async () => {
    render(<WordReview initial={page([wordTask(1), wordTask(2)])} query={QUERY} />);
    const button = (name: RegExp) => screen.getByRole("button", { name });
    button(/^Reject/).focus();
    act(() => void fireEvent.click(button(/^Reject/)));
    expect(screen.getByRole("group", { name: "Why reject it? Press 1 to 4" })).toBeTruthy();
    key("Escape");
    await waitFor(() => expect(document.activeElement).toBe(button(/^Reject/)));
    button(/^Correct/).focus();
    act(() => void fireEvent.click(button(/^Correct/)));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText("Word or phrase")));
    act(() => void fireEvent.keyDown(screen.getByLabelText("Word or phrase"), { key: "Escape" }));
    await waitFor(() => expect(document.activeElement).toBe(button(/^Correct/)));
    // Opened with a key: Escape goes back to the word's heading.
    key("r");
    key("Escape");
    await waitFor(() => expect(document.activeElement).toBe(heading()));
  });

  it("an already-decided word moves on; other errors stay on the word", async () => {
    render(<WordReview initial={page([wordTask(1), wordTask(2)])} query={QUERY} />);
    vi.mocked(fetch).mockImplementationOnce(async () => new Response(JSON.stringify({ error: { code: "already_decided", message: "You've already decided this task." } }), { status: 409 }));
    key("a");
    await waitFor(() => expect(status().textContent).toBe("“[word 1]” was already decided. Here's the next word."));
    await waitFor(() => expect(heading().textContent).toContain("[word 2]"));
    vi.mocked(fetch).mockImplementationOnce(async () => new Response("{}", { status: 503 }));
    key("a");
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(heading().textContent).toContain("[word 2]");
  });

  it("loads the next page before the list runs out, at the offset of the words still waiting", async () => {
    queueReply = () => page([wordTask(4), wordTask(5)], 5);
    render(<WordReview initial={page([wordTask(1), wordTask(2), wordTask(3)], 5)} query={QUERY} />);
    const list = screen.getByRole("navigation", { name: "Words in this list" });
    await waitFor(() => expect(within(list).getAllByRole("button")).toHaveLength(5));
    const more = calls.find((c) => c.url.startsWith("/api/v1/reviewer/queue"))!;
    expect(new URL(more.url, "http://x").searchParams.get("offset")).toBe("3");
  });

  it("a filter reloads the list for it and the URL follows", async () => {
    const replace = vi.spyOn(window.history, "replaceState");
    queueReply = () => page([wordTask(7, {}, { topic: null })], 1);
    render(<WordReview initial={page([wordTask(1)])} query={QUERY} />);
    act(() => void fireEvent.change(screen.getByLabelText("Topic"), { target: { value: "none" } }));
    await waitFor(() => expect(heading().textContent).toContain("[word 7]"));
    const url = new URL(calls.at(-1)!.url, "http://x");
    expect(url.searchParams.get("topic")).toBe("none");
    expect(replace).toHaveBeenLastCalledWith(null, "", "/reviewer/words?lang=sw&topic=none");
    expect(status().textContent).toBe("1 word to review in No topic.");
  });

  it("has no axe violations, with the reason picker and the correction open", async () => {
    const { container } = render(<WordReview initial={page([wordTask(1), wordTask(2)])} query={QUERY} />);
    const run = async () => (await axe.run(container, { rules: { "color-contrast": { enabled: false } } })).violations.map((v) => v.id);
    expect(await run()).toEqual([]);
    key("r");
    expect(await run()).toEqual([]);
    key("Escape");
    key("e");
    expect(await run()).toEqual([]);
  });
});
