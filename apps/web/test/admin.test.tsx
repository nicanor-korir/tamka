import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AdminProblem, AdminShell } from "@/app/admin/AdminShell";
import { AudioView } from "@/app/admin/audio/AudioView";
import { AuditView } from "@/app/admin/audit/AuditView";
import { OverviewView } from "@/app/admin/OverviewView";
import { PeopleDesk } from "@/app/admin/people/PeopleDesk";
import { ScheduledDeletions } from "@/app/admin/people/ScheduledDeletions";
import { ReviewersView } from "@/app/admin/reviewers/ReviewersView";
import {
  grantMessage,
  languageLabel,
  overturnedLine,
  param,
  query,
  revokeMessage,
  transcodeLine,
  transcodeSummary,
  type AudioPage,
  type LanguageHealth,
  type Overview,
  type PeoplePage,
  type Person,
  type RoleEventsPage,
  type Status,
} from "@/lib/admin/api";

const router = { refresh: vi.fn(), push: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const LANGS = [
  { code: "sw", name: "Kiswahili" },
  { code: "kln-nandi", name: "Nandi" },
];

const zero = { verified: 0, pending_review: 0, rejected: 0, ai_generated: 0 };
const health = (over: Partial<LanguageHealth> = {}): LanguageHealth => ({
  code: "sw",
  name: "Kiswahili",
  status: "core",
  lexemes: { ...zero, verified: 52, pending_review: 27, rejected: 3 },
  items: { ...zero, verified: 41, pending_review: 12 },
  open_tasks: { items: 12, words: 27 },
  pending_candidates: 27,
  audio: { needs_audio: 30, native: 28, synthetic: 0, none: 2 },
  reviewers: { leads: 1, regular: 2 },
  decisions_7d: 14,
  applications: 2,
  ...over,
});

const overview: Overview = {
  languages: [health(), health({ code: "kln-nandi", name: "Nandi", status: "beta", applications: 0, decisions_7d: 0 })],
  window_days: 7,
  generated_at: "2026-11-24T14:05:00Z",
};

const status: Status = {
  version: "0.1.0",
  env: "staging",
  git_sha: "0123456789abcdef0123456789abcdef01234567",
  migration: "0019_reviewer_signup",
  latest_eval_run: { id: "2026-11-24T154352Z-3f3a452", created_at: "2026-11-24T15:43:52Z", git_sha: "a".repeat(40) },
  latest_probe_run: null,
};

const person = (over: Partial<Person> = {}): Person => ({
  id: "u-1",
  email: "wanjiru@example.com",
  created_at: "2026-11-20T08:00:00Z",
  roles: ["reviewer"],
  languages: [{ lang: "sw", dialect: "standard", is_lead: true }],
  last_decision_at: "2026-11-24T09:00:00Z",
  you: false,
  ...over,
});

const people = (over: Partial<PeoplePage> = {}): PeoplePage => ({
  people: [person({ id: "me", email: "owner@example.com", roles: ["admin"], languages: [], you: true, last_decision_at: null }), person()],
  total: 2,
  limit: 50,
  offset: 0,
  q: "",
  ...over,
});

const calls: Array<{ url: string; method: string; body?: unknown; headers: Record<string, string> }> = [];
let reply: (url: string, body: unknown) => Response;

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  calls.length = 0;
  router.refresh.mockClear();
  reply = () => new Response("{}", { status: 404 });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const body = init.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ url, method: init.method ?? "GET", body, headers: (init.headers ?? {}) as Record<string, string> });
      return reply(url, body);
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const noAxe = async (container: HTMLElement) => {
  const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
  expect(results.violations.map((v) => v.id)).toEqual([]);
};

describe("admin helpers", () => {
  it("words role changes, the agreement figure and transcodes", () => {
    const out = { changed: true, created_account: false, person: person() };
    expect(grantMessage(out, "lead", "Nandi")).toBe("wanjiru@example.com is now a lead reviewer for Nandi.");
    expect(grantMessage({ ...out, created_account: true }, "reviewer", "Kiswahili")).toContain("Tamka created an account");
    expect(grantMessage({ ...out, changed: false }, "admin", null)).toBe("wanjiru@example.com is already an admin. Nothing changed.");
    expect(revokeMessage(out, "the admin role")).toBe("Removed the admin role from wanjiru@example.com.");
    expect(overturnedLine({ approvals: 0, overturned: 0 })).toBe("No approvals yet");
    expect(overturnedLine({ approvals: 4, overturned: 1 })).toBe("1 of 4");
    expect(overturnedLine({ approvals: 40, overturned: 3 })).toBe("3 of 40 (8%)");
    expect(languageLabel({ lang: "kln-nandi", dialect: "nandi", is_lead: true }, () => "Nandi")).toBe("Nandi · nandi (lead)");
    expect(query({ q: "a b", role: "", offset: null, before: 7 })).toBe("?q=a+b&before=7");
    expect(query({})).toBe("");
    expect(param([" x ", "y"])).toBe("x");
    const done = { id: "c", outcome: "transcoded" as const, old_key: "a.webm", new_key: "a.opus", old_bytes: 2048, new_bytes: 1024, reason: null };
    expect(transcodeLine(done)).toBe("Converted a.webm (2.0 KB) to Opus (1.0 KB)");
    expect(transcodeLine({ ...done, outcome: "skipped", reason: "object_missing" })).toBe("Skipped a.webm: the file is missing or unreadable");
    expect(transcodeSummary({ results: [done], remaining: 1 }, false)).toBe("Converted 1. 1 clip is still not Opus.");
    expect(transcodeSummary({ results: [], remaining: 0 }, true)).toBe("Nothing to convert. 0 clips are still not Opus.");
  });
});

describe("<OverviewView>", () => {
  it("shows content health, review work, audio and operations in captioned tables", async () => {
    const { container } = render(
      <AdminShell current="overview">
        <OverviewView overview={overview} status={status} />
      </AdminShell>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Admin console" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Overview" }).getAttribute("aria-current")).toBe("page");
    const words = screen.getByRole("table", { name: "Words in the lexicon, by trust status" });
    const sw = within(words).getByRole("row", { name: /Kiswahili/ });
    expect(within(sw).getAllByRole("cell").map((c) => c.textContent)).toEqual(["52", "27", "3", "0"]);
    const work = screen.getByRole("table", { name: "Open tasks, reviewers and sign-ups per language" });
    const link = within(work).getByRole("link", { name: "2 Kiswahili sign-ups waiting" });
    expect(link.getAttribute("href")).toBe("/reviewer/applications?lang=sw");
    expect(screen.getByRole("table", { name: "Audio coverage of verified items" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "0123456" }).getAttribute("href")).toContain("/commit/0123456789abcdef");
    expect(screen.getByText("0019_reviewer_signup")).toBeTruthy();
    expect(screen.getByRole("link", { name: "See the Export reviews runs on GitHub" })).toBeTruthy();
    expect(screen.getAllByText("None imported yet")).toHaveLength(1); // the probe
    await noAxe(container);
  });

  it("says so when the status didn't answer, and the gate explains 403", () => {
    render(<OverviewView overview={overview} status={null} />);
    expect(screen.getByText(/The status service didn't answer/)).toBeTruthy();
    cleanup();
    render(<AdminProblem status={403} code="forbidden_role" />);
    expect(screen.getByRole("heading", { level: 1, name: "The admin console is for admins" })).toBeTruthy();
  });
});

describe("<PeopleDesk>", () => {
  it("grants a role by email with CSRF and reloads the list", async () => {
    reply = (_url, body) =>
      new Response(JSON.stringify({ changed: true, created_account: false, person: person({ email: (body as { email: string }).email }) }), { status: 200 });
    const { container } = render(<PeopleDesk page={people()} languages={LANGS} role="" lang="" />);
    await noAxe(container);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "kip@example.com" } });
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "lead" } });
    fireEvent.change(screen.getByLabelText("Language"), { target: { value: "kln-nandi" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Grant role" }));
    });
    const sent = calls.find((c) => c.url === "/api/v1/admin/roles/grant")!;
    expect(sent.body).toEqual({ email: "kip@example.com", role: "lead", lang: "kln-nandi", dialect: "standard" });
    expect(sent.headers["X-CSRF-Token"]).toBe("tok123");
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("kip@example.com is now a lead reviewer for Nandi."));
    expect(router.refresh).toHaveBeenCalled();
    expect((screen.getByLabelText("Email") as HTMLInputElement).value).toBe("");
  });

  it("an admin grant sends no language", async () => {
    reply = () => new Response(JSON.stringify({ changed: true, created_account: true, person: person({ email: "new@example.com" }) }), { status: 200 });
    render(<PeopleDesk page={people()} languages={LANGS} role="" lang="" />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "new@example.com" } });
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "admin" } });
    expect((screen.getByLabelText("Language") as HTMLSelectElement).disabled).toBe(true);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Grant role" }));
    });
    expect(calls[0]!.body).toEqual({ email: "new@example.com", role: "admin" });
  });

  it("changes a row's roles after a confirm, and never offers removing your own admin", async () => {
    reply = () => new Response(JSON.stringify({ changed: true, created_account: false, person: person() }), { status: 200 });
    render(<PeopleDesk page={people()} languages={LANGS} role="" lang="" />);
    const table = screen.getByRole("table", { name: "People with a role (2)" });
    const mine = within(table).getByRole("row", { name: /owner@example.com/ });
    expect(within(mine).queryByRole("button", { name: "Remove admin" })).toBeNull();
    expect(within(mine).getByText(/You can't remove your own admin role/)).toBeTruthy();
    const row = within(table).getByRole("row", { name: /wanjiru@example.com/ });
    fireEvent.click(within(row).getByText("Change roles"));
    fireEvent.click(within(row).getByRole("button", { name: "Remove lead for Kiswahili" }));
    const confirm = within(row).getByRole("group", { name: "Remove the lead role for Kiswahili from wanjiru@example.com?" });
    await act(async () => {
      fireEvent.click(within(confirm).getByRole("button", { name: "Yes, remove" }));
    });
    expect(calls.find((c) => c.url === "/api/v1/admin/roles/revoke")!.body).toEqual({ user_id: "u-1", role: "lead", lang: "sw" });
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Removed the lead role for Kiswahili from wanjiru@example.com."));
  });

  it("shows the API's refusal", async () => {
    reply = () => new Response(JSON.stringify({ error: { code: "last_admin", message: "That's the last admin." } }), { status: 409 });
    render(<PeopleDesk page={people({ people: [person({ roles: ["admin"], languages: [] })], total: 1 })} languages={LANGS} role="" lang="" />);
    fireEvent.click(screen.getByText("Change roles"));
    fireEvent.click(screen.getByRole("button", { name: "Remove admin" }));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Yes, remove" }));
    });
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("That's the last admin."));
    expect(router.refresh).not.toHaveBeenCalled();
  });

  it("M8-03: a person scheduled for deletion is tagged with the date", () => {
    render(<PeopleDesk page={people({ people: [person({ deletion_due_at: "2026-12-24T10:00:00Z" })], total: 1 })} languages={LANGS} role="" lang="" />);
    expect(screen.getByText("Deletion on 24 Dec 2026")).toBeTruthy();
  });

  it("pages long lists with the filters kept", () => {
    render(<PeopleDesk page={people({ total: 120, q: "ex" })} languages={LANGS} role="lead" lang="sw" />);
    expect(screen.getByRole("link", { name: "Next" }).getAttribute("href")).toBe("/admin/people?q=ex&role=lead&lang=sw&offset=50");
    expect(screen.getByRole("table", { name: "Accounts whose email contains “ex” (120)" })).toBeTruthy();
  });
});

describe("<ScheduledDeletions>", () => {
  const page = {
    scheduled: [{ user_id: "u-9", email: "leaving@example.com", requested_at: "2026-11-24T10:00:00Z", due_at: "2026-12-24T10:00:00Z", roles: ["reviewer" as const] }],
    final_action: "retain" as const,
    grace_days: 30,
  };

  it("lists each with its date, and restores one", async () => {
    reply = (url) => (url === "/api/v1/admin/deletions/u-9/restore" ? new Response(JSON.stringify({ restored: true }), { status: 200 }) : new Response("{}", { status: 404 }));
    const { container } = render(<ScheduledDeletions page={page} />);
    const table = screen.getByRole("table", { name: "Accounts scheduled for deletion (1)" });
    const row = within(table).getByRole("row", { name: /leaving@example.com/ });
    expect(row.textContent).toContain("24 Nov 2026");
    expect(row.textContent).toContain("24 Dec 2026");
    expect(row.textContent).toContain("Reviewer");
    expect(screen.getByText(/everything is kept, the email too/)).toBeTruthy();
    await noAxe(container);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Restore leaving@example.com" }));
    });
    await waitFor(() => expect(screen.getByText("Restored leaving@example.com. They can sign in again.")).toBeTruthy());
    expect(calls.at(-1)).toMatchObject({ url: "/api/v1/admin/deletions/u-9/restore", method: "POST" });
    expect(calls.at(-1)!.headers["X-CSRF-Token"]).toBe("tok123");
    expect(router.refresh).toHaveBeenCalled();
  });

  it("says so when there are none", () => {
    render(<ScheduledDeletions page={{ ...page, scheduled: [] }} />);
    expect(screen.getByText("No account is scheduled for deletion.")).toBeTruthy();
  });
});

describe("<AuditView> and <ReviewersView>", () => {
  const log: RoleEventsPage = {
    events: [
      { id: 9, event: "granted", role: "lead", lang: "kln-nandi", user: { id: "u-1", email: "kip@example.com" }, actor: { id: "me", email: "owner@example.com" }, emailed: false, created_at: "2026-11-24T14:05:00Z" },
      { id: 8, event: "declined", role: "reviewer", lang: "sheng", user: null, actor: null, emailed: true, created_at: "2026-11-23T10:00:00Z" },
    ],
    next_before: 8,
  };

  it("lists role changes with who did them and pages back", async () => {
    const { container } = render(<AuditView page={log} filters={{ lang: "", event: "", role: "" }} languages={LANGS} before="" />);
    const table = screen.getByRole("table", { name: "Role changes, newest first" });
    const granted = within(table).getByRole("row", { name: /24 Nov 2026, 14:05 UTC/ });
    expect(within(granted).getAllByRole("cell").map((c) => c.textContent)).toEqual(["Granted", "Lead reviewer", "Nandi", "kip@example.com", "owner@example.com", "–"]);
    const declined = within(table).getByRole("row", { name: /23 Nov 2026/ });
    expect(within(declined).getByText("Applicant (no account)")).toBeTruthy();
    expect(within(declined).getByText("Admin CLI")).toBeTruthy();
    expect(within(declined).getByText("Yes")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Older" }).getAttribute("href")).toBe("/admin/audit?before=8");
    await noAxe(container);
  });

  it("shows reviewer quality, leads tagged", async () => {
    const { container } = render(
      <ReviewersView
        lang=""
        languages={LANGS}
        reviewers={[{ user_id: "u-1", email: "kip@example.com", lang: "kln-nandi", is_lead: true, decisions: 12, approvals: 10, overturned: 1, last_active: "2026-11-24T09:00:00Z" }]}
      />,
    );
    const row = screen.getByRole("row", { name: /kip@example.com/ });
    expect(within(row).getByText("Lead")).toBeTruthy();
    expect(within(row).getByText("1 of 10 (10%)")).toBeTruthy();
    await noAxe(container);
  });
});

describe("<AudioView>", () => {
  const audio: AudioPage = {
    by_source: [
      { source: "native", listen_status: null, clips: 30 },
      { source: "synthetic", listen_status: "retired", clips: 23 },
    ],
    total: 55,
    opus: 53,
    not_opus: 2,
    old_clips: [
      { id: "c-1", source: "native", lang: "sw", target_kind: "item", target_id: "sw.u01.l01.i01", format: "webm", created_at: "2026-11-23T10:00:00Z" },
      { id: "c-2", source: "native", lang: "kln-nandi", target_kind: "lexeme", target_id: "kln-nandi.chamgei", format: "m4a", created_at: "2026-11-23T11:00:00Z" },
    ],
    listed: 50,
    transcode_max: 20,
  };

  it("lists old clips and transcodes a few at a time (a dry run first)", async () => {
    reply = (_url, body) => {
      const dry = (body as { dry_run: boolean }).dry_run;
      return new Response(
        JSON.stringify({
          results: [{ id: "c-1", outcome: dry ? "would_transcode" : "transcoded", old_key: "a.webm", new_key: "a.opus", old_bytes: 2048, new_bytes: 1024, reason: null }],
          remaining: dry ? 2 : 1,
        }),
        { status: 200 },
      );
    };
    const { container } = render(<AudioView audio={audio} languages={LANGS} />);
    expect(screen.getByText("Synthetic, retired")).toBeTruthy();
    expect(screen.getByRole("table", { name: "Recordings stored as the browser made them" })).toBeTruthy();
    await noAxe(container);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Check first (dry run)" }));
    });
    expect(calls[0]!.body).toEqual({ limit: 5, dry_run: true });
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Dry run: 1 would be converted. 2 clips are still not Opus."));
    expect(router.refresh).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Clips per run"), { target: { value: "20" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Transcode to Opus" }));
    });
    expect(calls[1]!.body).toEqual({ limit: 20, dry_run: false });
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Converted 1. 1 clip is still not Opus."));
    expect(screen.getByText("Converted a.webm (2.0 KB) to Opus (1.0 KB)")).toBeTruthy();
    expect(router.refresh).toHaveBeenCalled();
  });
});
