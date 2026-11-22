import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ReviewerDesk, decisionMessage } from "@/app/reviewer/ReviewerDesk";
import type { Queue } from "@/lib/trust/types";
import { detail, summary } from "./fixtures";

const first = detail("choose_meaning");
const second = detail("choose_target", { task: summary({ id: "task-2", item_id: "sw.u02.l02.i03", item_type: "choose_target", preview: "tomatoes", reports: 2, priority: 10, kind: "learner_report" }) });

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
    expect(within(items[1]!).getByText("tomatoes").getAttribute("lang")).toBe("sw");
    expect(within(items[1]!).getByText("2 reports")).toBeTruthy();
    expect(within(items[1]!).getByText("Priority 10")).toBeTruthy();
    expect(screen.getByRole("complementary", { name: "Quick guide" })).toBeTruthy();
  });

  it("after a decision: says what happened and opens the next task", async () => {
    render(<ReviewerDesk queue={queue()} lang="" task={first} />);
    await act(async () => void fireEvent.keyDown(window, { key: "a" }));
    await waitFor(() => expect(screen.getByText("Approved: 1 of 2 approvals. Another reviewer checks it next.")).toBeTruthy());
    await waitFor(() => expect(document.querySelector("article")?.getAttribute("data-task-id")).toBe("task-2"));
    expect(calls.find((c) => c.method === "POST")).toEqual({ url: "/api/v1/reviewer/tasks/task-1/decision", method: "POST", body: { decision: "approve", dialect: "standard", reasons: [] } });
    expect(screen.getByText("1 task left")).toBeTruthy();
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
});
