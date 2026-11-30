import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ReviewerDesk, decisionMessage, queueCardText, sessionProgress } from "@/app/reviewer/ReviewerDesk";
import type { Queue } from "@/lib/trust/types";
import { detail, summary } from "./fixtures";

const first = detail("choose_meaning");
const second = detail("choose_target", { task: summary({ id: "task-2", item_id: "sw.u02.l02.i03", item_type: "choose_target", preview: "tomatoes", title: "nyanya", subtitle_en: "tomatoes", reports: 2, priority: 10, kind: "learner_report" }) });

const queue = (tasks = [first.task, second.task]): Queue => ({ tasks, languages: { sw: ["standard"], ki: ["standard"] } });

let decisionReply: () => Response;
let queueReply: () => Queue;
const calls: Array<{ url: string; method: string; body?: unknown }> = [];

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  calls.length = 0;
  decisionReply = () => new Response(JSON.stringify({ task_status: "open", item_trust: "pending_review", item_revision: 1, approvals: 1, approvals_needed: 2 }), { status: 200 });
  queueReply = () => queue([second.task]);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, method: init.method ?? "GET", body: init.body ? JSON.parse(String(init.body)) : undefined });
      if (url.includes("/decision")) return decisionReply();
      if (url.startsWith("/api/v1/reviewer/queue")) return new Response(JSON.stringify(queueReply()), { status: 200 });
      if (url === "/api/v1/reviewer/tasks/task-2") return new Response(JSON.stringify(second), { status: 200 });
      if (url === "/api/v1/reviewer/tasks/task-1") return new Response(JSON.stringify(first), { status: 200 });
      return new Response("{}", { status: 404 });
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ReviewerDesk", () => {
  it("header, queue with report and priority badges, previews with lang", () => {
    render(<ReviewerDesk queue={queue()} lang="" task={first} />);
    expect(screen.getByText("Reviewer")).toBeTruthy();
    expect(screen.getByText("2 tasks left")).toBeTruthy();
    const select = screen.getByLabelText("Language") as HTMLSelectElement;
    expect([...select.options].map((o) => o.textContent)).toEqual(["All my languages", "Kiswahili", "Gĩkũyũ"]);
    const nav = screen.getByRole("navigation", { name: "Queue" });
    const items = within(nav).getAllByRole("button");
    expect(items[0]!.getAttribute("aria-current")).toBe("true");
    // Title: target-language text with its lang; subtitle: English meaning · exercise type.
    expect(within(items[0]!).getByText("tatu").getAttribute("lang")).toBe("sw");
    expect(within(items[0]!).getByText("three · Choose the meaning")).toBeTruthy();
    expect(within(items[1]!).getByText("nyanya").getAttribute("lang")).toBe("sw");
    expect(within(items[1]!).getByText("tomatoes · Choose the phrase")).toBeTruthy();
    expect(within(items[1]!).getByText("Learner report")).toBeTruthy();
    expect(within(items[1]!).getByText("2 reports")).toBeTruthy();
    expect(within(items[1]!).getByText("Priority 10")).toBeTruthy();
    expect(screen.getByRole("complementary", { name: "Quick guide" })).toBeTruthy();
  });

  it("queue card text per exercise type, falling back to the preview", () => {
    const t = (over: Parameters<typeof summary>[0]) => queueCardText(summary(over));
    expect(t({ item_type: "listen_type", title: "Nataka", subtitle_en: "I want" })).toEqual({ title: "Nataka", titleLang: "sw", subtitle: "I want · Type what you hear" });
    expect(t({ item_type: "match_pairs", title: "Match: nyanya, vitunguu", subtitle_en: "tomatoes, onions" }).subtitle).toBe("tomatoes, onions · Match pairs");
    expect(t({ lang: "ki", title: "Nĩ wega", title_lang: "ki", subtitle_en: "Thank you" }).titleLang).toBe("ki");
    expect(t({ lang: "kln-nandi", title: "x", title_lang: undefined }).titleLang).toBe("kln");
    expect(t({ lang: "sheng", title: "Niaje", title_lang: "sheng" }).titleLang).toBeUndefined();
    expect(t({ title: undefined, subtitle_en: undefined, preview: "tatu" })).toEqual({ title: "tatu", titleLang: "sw", subtitle: "Choose the meaning" });
  });

  it("R-10: links to word review with the words waiting, and counts every task, not just the page", () => {
    const { unmount } = render(<ReviewerDesk queue={{ ...queue(), total: 312, counts: { items: 48, words: 264 } }} lang="sw" task={first} />);
    const link = screen.getByRole("link", { name: "Review words (264)" });
    expect(link.getAttribute("href")).toBe("/reviewer/words?lang=sw");
    expect(screen.getByText("312 tasks left")).toBeTruthy();
    unmount();
    render(<ReviewerDesk queue={queue()} lang="" task={first} />);
    expect(screen.getByRole("link", { name: "Review words" }).getAttribute("href")).toBe("/reviewer/words");
  });

  it("session progress next to the tasks left", () => {
    expect(sessionProgress(3, 7)).toEqual({ value: 3, max: 10, label: "3 of 10 reviewed this session" });
    expect(sessionProgress(0, 0)).toEqual({ value: 0, max: 1, label: "0 of 0 reviewed this session" });
    render(<ReviewerDesk queue={queue()} lang="" task={first} />);
    expect(within(screen.getByRole("banner")).getByRole("progressbar", { name: "0 of 2 reviewed this session" })).toBeTruthy();
  });

  it("a lead for the task's language sees the lead note; not for other languages", () => {
    const { unmount } = render(<ReviewerDesk queue={{ ...queue(), leads: ["sw"] }} lang="" task={first} />);
    expect(screen.getByText("Lead reviewer: your approval counts as two.")).toBeTruthy();
    unmount();
    render(<ReviewerDesk queue={{ ...queue(), leads: ["ki"] }} lang="" task={first} />);
    expect(screen.queryByText("Lead reviewer: your approval counts as two.")).toBeNull();
  });

  it("after a decision: says what happened and opens the next task", async () => {
    render(<ReviewerDesk queue={queue()} lang="" task={first} />);
    await act(async () => void fireEvent.keyDown(window, { key: "a" }));
    await waitFor(() => expect(screen.getByText("Approved: 1 of 2 approvals. Another reviewer checks it next.")).toBeTruthy());
    await waitFor(() => expect(document.querySelector("article")?.getAttribute("data-task-id")).toBe("task-2"));
    expect(calls.find((c) => c.method === "POST")).toEqual({ url: "/api/v1/reviewer/tasks/task-1/decision", method: "POST", body: { decision: "approve", dialect: "standard", reasons: [] } });
    expect(screen.getByText("1 task left")).toBeTruthy();
    expect(screen.getByRole("progressbar", { name: "1 of 2 reviewed this session" }).getAttribute("aria-valuenow")).toBe("1");
    expect(document.activeElement?.textContent).toBe("Is this natural Kiswahili?");
  });

  it("409 already_decided refreshes the queue", async () => {
    decisionReply = () => new Response(JSON.stringify({ error: { code: "already_decided", message: "x" } }), { status: 409 });
    render(<ReviewerDesk queue={queue()} lang="" task={first} />);
    await act(async () => void fireEvent.keyDown(window, { key: "a" }));
    await waitFor(() => expect(screen.getByText("This one was already decided. Here's the latest queue.")).toBeTruthy());
    await waitFor(() => expect(document.querySelector("article")?.getAttribute("data-task-id")).toBe("task-2"));
  });

  it("switching language reloads the queue for it", async () => {
    render(<ReviewerDesk queue={queue()} lang="" task={first} />);
    await act(async () => void fireEvent.change(screen.getByLabelText("Language"), { target: { value: "ki" } }));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/v1/reviewer/queue?limit=50&lang=ki")).toBe(true));
  });

  it("an empty queue says so", () => {
    render(<ReviewerDesk queue={queue([])} lang="sw" task={null} />);
    expect(screen.getByText("0 tasks left")).toBeTruthy();
    expect(screen.getByText(/You're all caught up/)).toBeTruthy();
  });

  it("decision messages", () => {
    const out = { task_status: "resolved", item_trust: "verified", item_revision: 2, approvals: 2, approvals_needed: 2 };
    expect(decisionMessage("approve", out)).toBe("Approved. It's verified now, so learners will see it in lessons.");
    expect(decisionMessage("edit", { ...out, item_trust: "pending_review", approvals: 1 })).toBe(
      "Correction saved as revision 2. It has your approval (1 of 2) and needs 1 more.",
    );
    expect(decisionMessage("reject", out)).toMatch(/^Rejected/);
  });

  it("the first approval of a reported (already verified) item still asks for another reviewer", () => {
    const out = { task_status: "open", item_trust: "verified", item_revision: 1, approvals: 1, approvals_needed: 2 };
    expect(decisionMessage("approve", out)).toBe("Approved: 1 of 2 approvals. Another reviewer checks it next.");
  });
});
