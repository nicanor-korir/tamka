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
  areaLabel,
  grantMessage,
  hoursAgo,
  jobSummary,
  languageLabel,
  overturnedLine,
  param,
  query,
  revokeMessage,
  studioClipLine,
  studioSummary,
  transcodeLine,
  transcodeSummary,
  type AudioPage,
  type LanguageHealth,
  type Overview,
  type PeoplePage,
  type JobHeartbeat,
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

const beat = (over: Partial<JobHeartbeat> = {}): JobHeartbeat => ({
  job: "backup",
  last_run_at: "2026-11-25T03:31:00Z",
  last_ok: true,
  detail: "database + audio snapshot (tamka-staging); repository check: not tonight",
  last_ok_at: "2026-11-25T03:31:00Z",
  hours_since_ok: 5,
  stale: false,
  ...over,
});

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
      const body = typeof init.body === "string" ? JSON.parse(init.body) : init.body;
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

  it("C-01: words the grant email, the last language and the nightly jobs", () => {
    const out = { changed: true, created_account: false, person: person() };
    expect(grantMessage({ ...out, emailed: true }, "reviewer", "Nandi")).toBe(
      "wanjiru@example.com is now a Nandi reviewer. We emailed them a sign-in link (it works for 72 hours).",
    );
    expect(grantMessage({ ...out, emailed: false }, "admin", null)).toContain("We couldn't send the email");
    expect(grantMessage({ ...out, created_account: true }, "reviewer", "Nandi")).toBe(
      "wanjiru@example.com is now a Nandi reviewer. Tamka created an account for this email. They sign in with it at /save.",
    );
    expect(revokeMessage({ ...out, role_removed: true }, "Kiswahili")).toBe(
      "Removed Kiswahili from wanjiru@example.com. That was their last language, so the reviewer role went too.",
    );
    expect(areaLabel({ area: "Kapsabet" })).toBe("Area: Kapsabet");
    expect(areaLabel({ area: null })).toBe("");
    expect([hoursAgo(0), hoursAgo(1), hoursAgo(40)]).toEqual(["less than an hour ago", "1 hour ago", "40 hours ago"]);
    expect(jobSummary(beat())).toEqual({ state: "ok", text: "OK, last good run 5 hours ago." });
    expect(jobSummary(beat({ last_ok: false, hours_since_ok: 26 }))).toEqual({ state: "failed", text: "The last run failed; last good run 26 hours ago." });
    expect(jobSummary(beat({ stale: true, hours_since_ok: 40 })).state).toBe("overdue");
    expect(jobSummary(beat({ stale: true, last_ok: false, hours_since_ok: 50 })).text).toBe("Overdue: the last run failed; last good run 50 hours ago.");
    expect(jobSummary(beat({ last_run_at: null, last_ok: null, last_ok_at: null, hours_since_ok: null, stale: true })).state).toBe("overdue");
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
    // An API from before C-01 reports no jobs: the links stay.
    expect(screen.getAllByText(/The API doesn't report it yet/)).toHaveLength(2);
    await noAxe(container);
  });

  it("C-01 (A8): shows when the backup and the review export last reported, red when overdue", async () => {
    const withJobs: Status = {
      ...status,
      stale_after_hours: 36,
      jobs: [beat(), beat({ job: "export", last_ok: false, stale: true, hours_since_ok: 40, detail: "failed at: Export on staging" })],
    };
    const { container } = render(<OverviewView overview={overview} status={withJobs} />);
    const backup = container.querySelector('[data-job="backup"]')!;
    expect(backup.getAttribute("data-job-state")).toBe("ok");
    expect(backup.textContent).toContain("OK, last good run 5 hours ago.");
    expect(backup.textContent).toContain("database + audio snapshot");
    const exported = container.querySelector('[data-job="export"]')!;
    expect(exported.getAttribute("data-job-state")).toBe("overdue");
    expect(exported.textContent).toContain("Overdue: the last run failed; last good run 40 hours ago.");
    expect(exported.textContent).toContain("failed at: Export on staging");
    expect(screen.getByText("Last backup")).toBeTruthy();
    expect(screen.getByText("Last review export to git")).toBeTruthy();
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
    expect(sent.body).toEqual({ email: "kip@example.com", role: "lead", lang: "kln-nandi", dialect: "standard", send_email: true });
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
    expect(calls[0]!.body).toEqual({ email: "new@example.com", role: "admin", send_email: true });
  });

  it("C-01 (A6): the sign-in email can be unticked, and the notice says what went out", async () => {
    reply = () => new Response(JSON.stringify({ changed: true, created_account: false, emailed: true, person: person() }), { status: 200 });
    render(<PeopleDesk page={people()} languages={LANGS} role="" lang="" />);
    const box = screen.getByLabelText("Email them a sign-in link") as HTMLInputElement;
    expect(box.checked).toBe(true);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "wanjiru@example.com" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Grant role" }));
    });
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("We emailed them a sign-in link"));
    fireEvent.click(box);
    expect(box.checked).toBe(false);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "quiet@example.com" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Grant role" }));
    });
    expect(calls.at(-1)!.body).toMatchObject({ email: "quiet@example.com", send_email: false });
  });

  it("C-01 (A4, A7): shows the area someone gave, and warns that the last language takes the role", async () => {
    const reviewer = person({ roles: ["reviewer"], languages: [{ lang: "kln-nandi", dialect: "standard", is_lead: false, area: "Kapsabet" }] });
    reply = () => new Response(JSON.stringify({ changed: true, created_account: false, role_removed: true, person: person({ roles: [], languages: [] }) }), { status: 200 });
    render(<PeopleDesk page={people({ people: [reviewer], total: 1 })} languages={LANGS} role="" lang="" />);
    const row = screen.getByRole("row", { name: /wanjiru@example.com/ });
    expect(within(row).getByText("Area: Kapsabet")).toBeTruthy();
    fireEvent.click(within(row).getByText("Change roles"));
    fireEvent.click(within(row).getByRole("button", { name: "Remove Nandi" }));
    expect(within(row).getByText(/It's their last language, so the reviewer role goes too/)).toBeTruthy();
    await act(async () => {
      fireEvent.click(within(row).getByRole("button", { name: "Yes, remove" }));
    });
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("so the reviewer role went too"));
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
    studio: { consent: true, credit_name: "Owner Name", imported: 0, max_mb: 64, max_clips: 400 },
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

  it("asks for a credited voice consent before a studio import", async () => {
    const { container } = render(<AudioView audio={{ ...audio, studio: { ...audio.studio, consent: false, credit_name: null } }} languages={LANGS} />);
    const panel = screen.getByRole("region", { name: "Import studio recordings" });
    expect(within(panel).getByText(/Give your voice consent first/)).toBeTruthy();
    expect(within(panel).queryByLabelText(/Studio zip/)).toBeNull();
    expect(within(panel).getByRole("button", { name: "Give voice consent" })).toBeTruthy();
    await noAxe(container);
  });

  it("uploads a studio zip and says what happened to each clip", async () => {
    reply = () =>
      new Response(
        JSON.stringify({
          speaker: "owner_001",
          lang: "kln-nandi",
          imported: 1,
          replaced: 0,
          skipped: 1,
          results: [
            { line_id: "l-1", lexeme_id: "kln-nandi.chamgei", text: "Chamgei", outcome: "imported", reason: null, detail: null },
            { line_id: "l-2", lexeme_id: "kln-nandi.saisere", text: "Saisere", outcome: "skipped", reason: "has_native_clip", detail: null },
          ],
        }),
        { status: 200 },
      );
    const { container } = render(<AudioView audio={audio} languages={LANGS} />);
    const panel = screen.getByRole("region", { name: "Import studio recordings" });
    expect(within(panel).getByText(/credited to Owner Name/)).toBeTruthy();
    await noAxe(container);
    const zip = new File([new Uint8Array([0x50, 0x4b, 3, 4])], "clips.zip", { type: "application/zip" });
    fireEvent.change(within(panel).getByLabelText(/Studio zip/), { target: { files: [zip] } });
    fireEvent.click(within(panel).getByLabelText("Replace existing native clips"));
    await act(async () => {
      fireEvent.click(within(panel).getByRole("button", { name: "Import" }));
    });
    const sent = calls.find((c) => c.url.startsWith("/api/v1/admin/audio/studio-import"))!;
    expect(sent.url).toBe("/api/v1/admin/audio/studio-import?replace_existing=true");
    expect(sent.headers["X-CSRF-Token"]).toBe("tok123");
    expect(sent.body).toBe(zip);
    await waitFor(() => expect(within(panel).getByRole("status").textContent).toBe("1 imported, 0 replaced, 1 skipped."));
    expect(within(panel).getByText("Imported Chamgei (kln-nandi.chamgei)")).toBeTruthy();
    expect(within(panel).getByText("Skipped Saisere (kln-nandi.saisere): it has a native recording already")).toBeTruthy();
    expect(router.refresh).toHaveBeenCalled();
  });

  it("words studio results", () => {
    const c = { line_id: "l", lexeme_id: "x.y", text: null, outcome: "skipped" as const, reason: "invalid_wav", detail: "2 channels; expected mono" };
    expect(studioClipLine(c)).toBe("Skipped x.y: the WAV failed the studio's checks (2 channels; expected mono)");
    expect(studioClipLine({ ...c, outcome: "replaced", reason: null, detail: null, text: "T" })).toBe("Replaced T (x.y)");
    expect(studioSummary({ speaker: "s", lang: "l", imported: 2, replaced: 1, skipped: 0, results: [] })).toBe("2 imported, 1 replaced, 0 skipped.");
    // R-13: corpus sentences become pending phrases.
    const s = { line_id: "c-1", lexeme_id: "kln-nandi.a_b", text: "a b", kind: "sentence" as const, created: true, outcome: "imported" as const, reason: null, detail: null };
    expect(studioClipLine(s)).toBe("New pending phrase a b (kln-nandi.a_b)");
    expect(studioSummary({ speaker: "s", lang: "l", imported: 1, replaced: 0, skipped: 0, phrases_created: 1, results: [s] })).toBe(
      "1 imported, 0 replaced, 0 skipped. 1 new phrases wait for review.",
    );
  });
});
