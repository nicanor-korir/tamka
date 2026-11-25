import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApplicationsDesk } from "@/app/reviewer/applications/ApplicationsDesk";
import { WelcomeGuide } from "@/app/reviewer/ReviewerDesk";
import { agreementLine, declineMessage, inviteMessage, signedUp, type Application, type ApplicationsPage } from "@/lib/trust/applications";

const app = (over: Partial<Application> = {}): Application => ({
  id: 1,
  lang: "sw",
  email: "wa•••@example.com",
  email_masked: true,
  proficiency: "native",
  dialect: "Mombasa",
  note: "Evenings are best.",
  can_record: true,
  created_at: "2026-11-24T08:00:00Z",
  contacted_at: null,
  already_reviewer: false,
  ...over,
});

const page = (over: Partial<ApplicationsPage> = {}): ApplicationsPage => ({
  languages: [{ code: "sw", name: "Kiswahili", pending: 2 }],
  can_invite_lead: false,
  applications: [app(), app({ id: 2, email: "ot•••@example.com", proficiency: "fluent", dialect: null, note: null, can_record: false })],
  reviewers: [{ lang: "sw", reviewer: "le•••@example.com", you: true, is_lead: true, approvals: 12, overturned: 1 }],
  ...over,
});

let listReply: () => ApplicationsPage;
let actionReply: (url: string) => Response;
const calls: Array<{ url: string; method: string; body?: unknown; headers: Record<string, string> }> = [];

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  calls.length = 0;
  listReply = () => page({ languages: [{ code: "sw", name: "Kiswahili", pending: 1 }], applications: [page().applications[1]!] });
  actionReply = (url) =>
    new Response(JSON.stringify(url.endsWith("/invite") ? { id: 1, lang: "sw", role: "reviewer", emailed: true } : { id: 1, lang: "sw", emailed: true }), { status: 200 });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, method: init.method ?? "GET", body: init.body ? JSON.parse(String(init.body)) : undefined, headers: (init.headers ?? {}) as Record<string, string> });
      if (url.startsWith("/api/v1/reviewer/applications/")) return actionReply(url);
      if (url.startsWith("/api/v1/reviewer/applications")) return new Response(JSON.stringify(listReply()), { status: 200 });
      return new Response("{}", { status: 404 });
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("applications helpers", () => {
  it("words the outcomes", () => {
    expect(signedUp("2026-11-24T23:30:00Z")).toBe("Signed up 24 Nov 2026");
    expect(agreementLine({ approvals: 0, overturned: 0 })).toBe("No approvals yet");
    expect(agreementLine({ approvals: 3, overturned: 1 })).toBe("1 of 3 approvals later rejected or corrected");
    expect(agreementLine({ approvals: 40, overturned: 3 })).toBe("3 of 40 approvals later rejected or corrected (8%)");
    expect(inviteMessage({ id: 1, lang: "sw", role: "lead", emailed: true }, "x", "Kiswahili")).toBe(
      "x is now a lead reviewer for Kiswahili. We've emailed them a sign-in link that opens the reviewer desk.",
    );
    expect(inviteMessage({ id: 1, lang: "sw", role: "reviewer", emailed: false }, "x", "Kiswahili")).toContain("didn't go out");
    expect(declineMessage({ id: 1, lang: "sw", emailed: false }, "x", false)).toBe("Declined x. Their details are deleted; no email was sent.");
  });
});

describe("<ApplicationsDesk>", () => {
  it("lists sign-ups with level, dialect, note, audio and date, and reviewers' agreement", async () => {
    const { container } = render(<ApplicationsDesk initial={page()} lang="" />);
    expect(screen.getByRole("heading", { level: 1, name: "Reviewer applications" })).toBeTruthy();
    const first = screen.getByRole("article", { name: "wa•••@example.com" });
    expect(within(first).getByText("Native speaker")).toBeTruthy();
    expect(within(first).getByText("Can record audio")).toBeTruthy();
    expect(within(first).getByText("Mombasa")).toBeTruthy();
    expect(within(first).getByText("Evenings are best.")).toBeTruthy();
    expect(within(first).getByText("Signed up 24 Nov 2026")).toBeTruthy();
    const second = screen.getByRole("article", { name: "ot•••@example.com" });
    expect(within(second).getByText("Fluent, not native")).toBeTruthy();
    expect(within(second).getByText("Not given")).toBeTruthy();
    expect(screen.queryByLabelText("Invite as")).toBeNull(); // leads invite reviewers only
    expect(screen.getByText("1 of 12 approvals later rejected or corrected (8%)")).toBeTruthy();
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });

  it("Invite sends the role with CSRF, announces it, removes the card and moves focus", async () => {
    render(<ApplicationsDesk initial={page()} lang="" />);
    const first = screen.getByRole("article", { name: "wa•••@example.com" });
    await act(async () => {
      fireEvent.click(within(first).getByRole("button", { name: "Invite" }));
    });
    const sent = calls.find((c) => c.url === "/api/v1/reviewer/applications/1/invite")!;
    expect(sent.method).toBe("POST");
    expect(sent.body).toEqual({ role: "reviewer" });
    expect(sent.headers["X-CSRF-Token"]).toBe("tok123");
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("wa•••@example.com is now a Kiswahili reviewer. We've emailed them"));
    expect(screen.queryByRole("article", { name: "wa•••@example.com" })).toBeNull();
    await waitFor(() => expect(document.activeElement?.id).toBe("application-2-title"));
  });

  it("an admin can invite a lead", async () => {
    render(<ApplicationsDesk initial={page({ can_invite_lead: true })} lang="" />);
    const first = screen.getByRole("article", { name: "wa•••@example.com" });
    fireEvent.change(within(first).getByLabelText("Invite as"), { target: { value: "lead" } });
    await act(async () => {
      fireEvent.click(within(first).getByRole("button", { name: "Invite" }));
    });
    expect(calls.find((c) => c.url.endsWith("/1/invite"))!.body).toEqual({ role: "lead" });
  });

  it("a failed invitation email keeps the card and says so", async () => {
    actionReply = () => new Response(JSON.stringify({ id: 1, lang: "sw", role: "reviewer", emailed: false }), { status: 200 });
    listReply = () => page();
    render(<ApplicationsDesk initial={page()} lang="" />);
    await act(async () => {
      fireEvent.click(within(screen.getByRole("article", { name: "wa•••@example.com" })).getByRole("button", { name: "Invite" }));
    });
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("the invitation email didn't go out"));
    expect(screen.getByRole("article", { name: "wa•••@example.com" })).toBeTruthy();
  });

  it("Decline asks first, can skip the email, then deletes", async () => {
    render(<ApplicationsDesk initial={page()} lang="" />);
    const first = screen.getByRole("article", { name: "wa•••@example.com" });
    fireEvent.click(within(first).getByRole("button", { name: "Decline…" }));
    const confirm = within(first).getByRole("group", { name: "Decline wa•••@example.com?" });
    const box = within(confirm).getByLabelText("Send them a polite email") as HTMLInputElement;
    expect(box.checked).toBe(true);
    await waitFor(() => expect(document.activeElement).toBe(box));
    fireEvent.click(box);
    await act(async () => {
      fireEvent.click(within(confirm).getByRole("button", { name: "Decline and delete" }));
    });
    expect(calls.find((c) => c.url.endsWith("/1/decline"))!.body).toEqual({ send_email: false });
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Declined wa•••@example.com. Their details are deleted; no email was sent."));
  });

  it("two reviewers masked to the same address both show, without a React key warning", () => {
    const errors = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const twin = { lang: "sw", reviewer: "e2•••@example.com", you: false, is_lead: false, approvals: 0, overturned: 0 };
    render(<ApplicationsDesk initial={page({ reviewers: [twin, { ...twin, you: true }] })} lang="" />);
    expect(screen.getAllByText("e2•••@example.com")).toHaveLength(2);
    expect(errors.mock.calls.map((c) => String(c[0]))).not.toContainEqual(expect.stringContaining("same key"));
    errors.mockRestore();
  });

  it("says when nothing is waiting", () => {
    render(<ApplicationsDesk initial={page({ applications: [], languages: [{ code: "sheng", name: "Sheng", pending: 0 }], reviewers: [] })} lang="" />);
    expect(screen.getByText(/No sign-ups are waiting for Sheng/)).toBeTruthy();
    expect(screen.getByText("No reviewers for Sheng yet.")).toBeTruthy();
  });
});

describe("<WelcomeGuide>", () => {
  it("explains the four decisions, their keys and the rule that matters most", async () => {
    const done = vi.fn();
    const { container } = render(<WelcomeGuide onDone={done} />);
    expect(screen.getByRole("heading", { level: 2, name: "Welcome to the reviewer desk" })).toBeTruthy();
    for (const key of ["A", "E", "R", "S"]) expect(screen.getByText(key, { selector: "kbd" })).toBeTruthy();
    expect(screen.getByText("Never approve something you're unsure of.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Got it" }));
    expect(done).toHaveBeenCalledOnce();
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});
