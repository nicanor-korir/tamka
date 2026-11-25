/**
 * A-01 admin console, end to end: an admin opens /admin from the reviewer desk, grants a Nandi lead
 * on /admin/people, and the audit log shows the grant with who did it. A lead (not an admin) gets
 * the gate and 403 from every /v1/admin route; a visitor without a session is sent to log in.
 * axe in light and dark on each console page with the e2e database's real data.
 */
import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { emailsTo, expectNoAxeViolations, grantAdmin, grantReviewer, heartbeat, signIn } from "./helpers";

const runId = (testInfo: TestInfo) => `${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}`;

async function axeBothThemes(page: Page) {
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    await expectNoAxeViolations(page);
  }
  await page.emulateMedia({ colorScheme: "light" });
}

test.describe("A-01 admin console", () => {
  test("an admin grants a Nandi lead and the audit log shows it", async ({ browser }, testInfo) => {
    const run = runId(testInfo);
    const admin = `e2e-admin-${run}@example.com`;
    const lead = `e2e-new-lead-${run}@example.com`;
    // An admin who also reviews Kiswahili, so the reviewer desk opens for them.
    grantAdmin(admin);
    grantReviewer(admin, "sw");
    const context = await signIn(browser, admin, testInfo);
    try {
      const page = await context.newPage();
      await page.goto("/reviewer");
      await page.getByRole("link", { name: "Admin", exact: true }).click();
      await page.waitForURL((url) => url.pathname === "/admin");
      await expect(page.getByRole("heading", { level: 1, name: "Admin console" })).toBeVisible();
      await expect(page.getByRole("table", { name: "Words in the lexicon, by trust status" })).toBeVisible();
      await expect(page.getByRole("table", { name: "Words in the lexicon, by trust status" }).getByRole("row", { name: /Kiswahili/ })).toBeVisible();
      await expect(page.getByText("Database migration", { exact: true })).toBeVisible();
      await axeBothThemes(page);

      // Grant: by email, as a lead for Nandi.
      await page.getByRole("navigation", { name: "Admin console" }).getByRole("link", { name: "People and roles" }).click();
      await page.waitForURL((url) => url.pathname === "/admin/people");
      await page.getByLabel("Email", { exact: true }).fill(lead);
      await page.getByLabel("Role", { exact: true }).selectOption("lead");
      await page.getByLabel("Language", { exact: true }).selectOption("kln-nandi");
      await expect(page.getByLabel("Email them a sign-in link", { exact: true })).toBeChecked();
      await page.getByRole("button", { name: "Grant role", exact: true }).click();
      await expect(page.locator(".tk-banner").filter({ hasText: `${lead} is now a lead reviewer for Nandi.` })).toBeVisible();
      await expect(page.getByText(/Tamka created an account for this email/)).toBeVisible();
      // C-01 (A6): the grant emailed them a 72-hour sign-in link.
      await expect(page.locator(".tk-banner").filter({ hasText: "We emailed them a sign-in link" })).toBeVisible();

      // The person, found by email.
      await page.getByLabel("Email contains", { exact: true }).fill(lead);
      await page.getByRole("button", { name: "Search", exact: true }).click();
      await page.waitForURL((url) => url.searchParams.get("q") === lead);
      const row = page.getByRole("row", { name: new RegExp(lead.replace(/[.+]/g, "\\$&")) });
      await expect(row).toContainText("Reviewer");
      await expect(row).toContainText("Nandi (lead)");
      await axeBothThemes(page);

      // The audit log, filtered to Nandi grants: the grant, by this admin.
      await page.getByRole("navigation", { name: "Admin console" }).getByRole("link", { name: "Audit log" }).click();
      await page.waitForURL((url) => url.pathname === "/admin/audit");
      await page.getByLabel("Language", { exact: true }).selectOption("kln-nandi");
      await page.getByLabel("Action", { exact: true }).selectOption("granted");
      await page.getByRole("button", { name: "Filter", exact: true }).click();
      await page.waitForURL((url) => url.searchParams.get("event") === "granted");
      const event = page.getByRole("row").filter({ hasText: lead });
      await expect(event).toHaveCount(1);
      await expect(event).toContainText("Granted");
      await expect(event).toContainText("Lead reviewer");
      await expect(event).toContainText(admin);
      await axeBothThemes(page);

      // Reviewer quality and audio open too (axe with real data).
      for (const [link, h1] of [
        ["Reviewer quality", "Reviewer quality"],
        ["Audio", "Audio"],
      ] as const) {
        await page.getByRole("navigation", { name: "Admin console" }).getByRole("link", { name: link, exact: true }).click();
        await expect(page.getByRole("heading", { level: 1, name: h1 })).toBeVisible();
        await axeBothThemes(page);
      }
    } finally {
      await context.close();
    }
  });

  test("C-01: a console grant emails a sign-in link that opens the reviewer desk", async ({ browser }, testInfo) => {
    const run = runId(testInfo);
    const admin = `e2e-admin-mail-${run}@example.com`;
    const reviewer = `e2e-granted-${run}@example.com`;
    grantAdmin(admin);
    const context = await signIn(browser, admin, testInfo);
    try {
      const page = await context.newPage();
      await page.goto("/admin/people");
      await page.getByLabel("Email", { exact: true }).fill(reviewer);
      await page.getByLabel("Role", { exact: true }).selectOption("reviewer");
      await page.getByLabel("Language", { exact: true }).selectOption("sw");
      await page.getByRole("button", { name: "Grant role", exact: true }).click();
      await expect(page.locator(".tk-banner").filter({ hasText: "We emailed them a sign-in link" })).toBeVisible();
      await expect.poll(() => emailsTo(reviewer).length, { timeout: 10_000 }).toBe(1);
      const [mail] = emailsTo(reviewer);
      expect(mail!.subject).toBe("You can now review Kiswahili on Tamka");
      expect(mail!.subject).not.toContain(reviewer);
      expect(mail!.text).toContain("72 hours");
      // The audit log says the email went out.
      await page.goto("/admin/audit?event=granted&lang=sw");
      await expect(page.getByRole("row").filter({ hasText: reviewer })).toHaveCount(1);
    } finally {
      await context.close();
    }
    // The link signs them in and opens the reviewer desk with the welcome.
    const fresh = await browser.newContext({ baseURL: testInfo.project.use.baseURL });
    try {
      const me = await fresh.newPage();
      await me.goto(emailsTo(reviewer)[0]!.link!);
      await me.waitForURL((url) => url.pathname === "/reviewer" && url.searchParams.get("welcome") === "1");
      await expect(me.getByRole("region", { name: "Welcome to the reviewer desk" })).toBeVisible();
    } finally {
      await fresh.close();
    }
  });

  test("C-01: the overview shows when the backup and the review export last reported", async ({ browser }, testInfo) => {
    const run = runId(testInfo);
    const admin = `e2e-admin-ops-${run}@example.com`;
    grantAdmin(admin);
    heartbeat("backup", "ok", `e2e backup ${run}`);
    heartbeat("export", "failed", `e2e export ${run}`);
    const context = await signIn(browser, admin, testInfo);
    try {
      const page = await context.newPage();
      await page.goto("/admin");
      const backup = page.locator('[data-job="backup"]');
      await expect(backup).toContainText(`e2e backup ${run}`);
      await expect(backup).toHaveAttribute("data-job-state", "ok");
      await expect(backup).toContainText("OK, last good run less than an hour ago.");
      const exported = page.locator('[data-job="export"]');
      await expect(exported).toContainText(`e2e export ${run}`);
      await expect(exported).not.toHaveAttribute("data-job-state", "ok");
      await axeBothThemes(page);
    } finally {
      await context.close();
    }
  });

  test("a lead gets the gate and 403; a visitor is sent to log in", async ({ browser, page }, testInfo) => {
    const run = runId(testInfo);
    const lead = `e2e-lead-not-admin-${run}@example.com`;
    grantReviewer(lead, "sw", { lead: true });
    const context = await signIn(browser, lead, testInfo);
    try {
      const desk = await context.newPage();
      await desk.goto("/reviewer");
      await expect(desk.getByRole("link", { name: "Applications", exact: true })).toBeVisible();
      await expect(desk.getByRole("link", { name: "Admin", exact: true })).toHaveCount(0);
      await desk.goto("/admin/people");
      await expect(desk.getByRole("heading", { level: 1, name: "The admin console is for admins" })).toBeVisible();
      await expectNoAxeViolations(desk);
      for (const path of ["status", "overview", "people", "role-events", "reviewers", "audio"]) {
        const res = await desk.request.get(`/api/v1/admin/${path}`);
        expect(res.status(), path).toBe(403);
      }
      const csrf = (await context.cookies()).find((c) => c.name === "tamka_csrf")?.value ?? "";
      const grant = await desk.request.post("/api/v1/admin/roles/grant", {
        headers: { "X-CSRF-Token": csrf },
        data: { email: lead, role: "admin" },
      });
      expect(grant.status()).toBe(403);
    } finally {
      await context.close();
    }
    await page.goto("/admin");
    await page.waitForURL((url) => url.pathname === "/save");
  });
});
