/**
 * P7 reviewer sign-up, end to end: a speaker offers to review on /reviewers/join, the owner is
 * emailed, a lead invites them on /reviewer/applications, and the invitation's one-time link signs
 * them in on /reviewer with the welcome for new reviewers. A second sign-up is declined politely.
 * Emails come from the API's outbox (EMAIL_OUTBOX_DIR; REVIEWER_SIGNUP_NOTIFY in playwright.config).
 */
import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { emailsTo, expectNoAxeViolations, grantReviewer, newestLink, signIn } from "./helpers";

const OWNER_NOTIFY = "e2e-owner@example.com";
const runId = (testInfo: TestInfo) => `${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}`;

/** The newest banner with `text` (the page's aria-live result). */
const announced = (page: Page, text: RegExp | string) => page.locator(".tk-banner").filter({ hasText: text });

test.describe("P7 reviewer sign-up", () => {
  test("Sheng: sign up, the owner hears, a lead invites, the email link opens the welcome", async ({ browser, page }, testInfo) => {
    const run = runId(testInfo);
    const applicant = `e2e-applicant-${run}@example.com`;
    const area = `Eastlands ${run}`;

    // 1. The applicant. Sheng is paused for learners but open for reviewers.
    await page.goto("/reviewers/join?lang=sheng");
    await expect(page.getByRole("heading", { level: 1, name: "Help us build Sheng" })).toBeVisible();
    await expect(page.getByLabel("Language", { exact: true })).toHaveValue("sheng");
    await page.getByLabel("Email", { exact: true }).fill(applicant);
    await page.getByLabel("Native speaker", { exact: true }).check();
    await page.getByLabel(/Dialect or area/).fill(area);
    await page.getByLabel(/I can record audio/).check();
    await page.getByLabel("Tamka may email me about reviewing Sheng.", { exact: true }).check();
    await page.getByRole("button", { name: "Send", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Thank you!" })).toBeVisible();

    // The applicant is thanked (no links); the owner gets a notice that links to the page.
    await expect.poll(() => emailsTo(applicant).length, { timeout: 10_000 }).toBe(1);
    const [thanks] = emailsTo(applicant);
    expect(thanks!.subject).toBe("Thanks for offering to review Sheng");
    expect(thanks!.link).toBeNull();
    await expect.poll(() => emailsTo(OWNER_NOTIFY).some((m) => m.text.includes(applicant)), { timeout: 10_000 }).toBe(true);
    const notice = emailsTo(OWNER_NOTIFY).find((m) => m.text.includes(applicant))!;
    expect(notice.subject).toBe("New reviewer sign-up for Sheng");
    const noticeLink = new URL(notice.link!);
    expect(`${noticeLink.pathname}${noticeLink.search}`).toBe("/reviewer/applications?lang=sheng");

    // 2. A Sheng lead finds it from the reviewer desk and invites them.
    const lead = `e2e-lead-sheng-${run}@example.com`;
    grantReviewer(lead, "sheng", { lead: true });
    const leadContext = await signIn(browser, lead, testInfo);
    try {
      const desk = await leadContext.newPage();
      await desk.goto("/reviewer");
      await desk.getByRole("link", { name: "Applications", exact: true }).click();
      await desk.waitForURL((url) => url.pathname === "/reviewer/applications");
      await expect(desk.getByRole("heading", { level: 1, name: "Reviewer applications" })).toBeVisible();
      const card = desk.locator("article", { hasText: area });
      await expect(card).toBeVisible();
      await expect(card.getByRole("heading", { level: 3 })).toHaveText("e2•••@example.com"); // masked for a lead
      await expect(card.getByText("Native speaker", { exact: true })).toBeVisible();
      await expect(card.getByText("Can record audio", { exact: true })).toBeVisible();
      for (const colorScheme of ["light", "dark"] as const) {
        await desk.emulateMedia({ colorScheme });
        await expectNoAxeViolations(desk);
      }
      await desk.emulateMedia({ colorScheme: "light" });
      // A lead only manages their own languages.
      expect((await desk.request.get("/api/v1/reviewer/applications?lang=sw")).status()).toBe(403);

      await card.getByRole("button", { name: "Invite", exact: true }).click();
      await expect(announced(desk, "is now a Sheng reviewer. We've emailed them a sign-in link")).toBeVisible();
      await expect(card).toHaveCount(0);
    } finally {
      await leadContext.close();
    }

    // 3. The invitation's link signs them in and opens the reviewer desk with the welcome.
    await expect.poll(() => newestLink(applicant), { timeout: 10_000 }).not.toBeNull();
    const invitation = emailsTo(applicant).at(-1)!;
    expect(invitation.subject).toBe("You're invited to review Sheng on Tamka");
    const fresh = await browser.newContext({ baseURL: testInfo.project.use.baseURL });
    try {
      const me = await fresh.newPage();
      await me.goto(newestLink(applicant)!);
      await me.waitForURL((url) => url.pathname === "/reviewer" && url.searchParams.get("welcome") === "1");
      const welcome = me.getByRole("region", { name: "Welcome to the reviewer desk" });
      await expect(welcome).toBeVisible();
      await expect(welcome).toContainText("Never approve something you're unsure of.");
      await expectNoAxeViolations(me);
      await me.getByRole("button", { name: "Got it", exact: true }).click();
      await expect(welcome).toHaveCount(0);
      await expect(me.getByRole("heading", { name: "Queue", exact: true })).toBeFocused();
      const roles = ((await (await me.request.get("/api/v1/me")).json()) as { roles: string[] }).roles;
      expect(roles).toContain("reviewer");
    } finally {
      await fresh.close();
    }
  });

  test("a Nandi lead declines a sign-up with a polite email, and it's deleted", async ({ browser, page }, testInfo) => {
    const run = runId(testInfo);
    const applicant = `e2e-declined-${run}@example.com`;
    const area = `Kapsabet ${run}`;
    await page.request.post("/api/v1/session/guest");
    const csrf = (await page.context().cookies()).find((c) => c.name === "tamka_csrf")?.value ?? "";
    const offer = await page.request.post("/api/v1/reviewer-interest", {
      headers: { "X-CSRF-Token": csrf },
      data: { email: applicant, lang: "kln-nandi", proficiency: "fluent", dialect: area, consent: true },
    });
    expect(offer.status()).toBe(204);

    const lead = `e2e-lead-nandi-${run}@example.com`;
    grantReviewer(lead, "kln-nandi", { lead: true });
    const leadContext = await signIn(browser, lead, testInfo);
    try {
      const desk = await leadContext.newPage();
      await desk.goto("/reviewer/applications?lang=kln-nandi");
      const card = desk.locator("article", { hasText: area });
      await expect(card.getByText("Fluent, not native", { exact: true })).toBeVisible();
      await card.getByRole("button", { name: "Decline…", exact: true }).click();
      const polite = card.getByLabel("Send them a polite email", { exact: true });
      await expect(polite).toBeChecked();
      await expect(polite).toBeFocused();
      await card.getByRole("button", { name: "Decline and delete", exact: true }).click();
      await expect(announced(desk, "We've sent them a polite email and deleted their details.")).toBeVisible();
      await expect(card).toHaveCount(0);
    } finally {
      await leadContext.close();
    }
    await expect.poll(() => emailsTo(applicant).map((m) => m.subject), { timeout: 10_000 }).toContain("About reviewing Nandi on Tamka");
    expect(emailsTo(applicant).every((m) => m.link === null)).toBe(true);
  });
});
