/**
 * R-14 lead lesson sign-off e2e against the real API, database and loaded content (CI:
 * SERVE_PENDING_CONTENT=false). A Nandi lead opens the lesson list (only lessons waiting), opens a
 * Unit 16 template lesson, drops its first item with a reason, approves the rest in one step after
 * the confirm summary, and learners then get exactly the kept items. A Nandi reviewer who isn't a
 * lead gets the gate and no link on the desk. axe in light and dark. Tests never write language
 * content: the lesson's words are already verified; only trust changes, in the throwaway database.
 */
import { expect, test, type BrowserContext } from "@playwright/test";
import { expectNoAxeViolations, grantReviewer, signIn } from "./helpers";

interface Lesson {
  items: Array<{ item: { id: string }; task_id: string | null }>;
}

test.describe("R-14 lesson sign-off", () => {
  test.describe.configure({ mode: "serial" });
  let lead: BrowserContext;
  let other: BrowserContext;
  let lessonId = "";

  test.beforeAll(async ({ browser }, testInfo) => {
    const run = `${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}`;
    grantReviewer(`e2e-signoff-lead-${run}@example.com`, "kln-nandi", { lead: true });
    grantReviewer(`e2e-signoff-reviewer-${run}@example.com`, "kln-nandi");
    lead = await signIn(browser, `e2e-signoff-lead-${run}@example.com`, testInfo);
    other = await signIn(browser, `e2e-signoff-reviewer-${run}@example.com`, testInfo);
    // A retry signs a fresh lesson (the first one is signed already).
    lessonId = `kln-nandi.u16.l0${5 + testInfo.retry}`;
  });
  test.afterAll(async () => {
    await lead.close();
    await other.close();
  });

  test("a non-lead gets the gate and no link", async () => {
    const page = await other.newPage();
    await page.goto("/reviewer?lang=kln-nandi");
    await expect(page.locator("#queue-title")).toBeVisible();
    await expect(page.getByRole("link", { name: "Sign off lessons" })).toHaveCount(0);
    await page.goto("/reviewer/lessons?lang=kln-nandi");
    await expect(page.getByRole("heading", { level: 1, name: "We couldn't open lesson sign-off" })).toBeVisible();
    await expect(page.getByText("Signing off a whole lesson is for lead reviewers.", { exact: false })).toBeVisible();
    await page.close();
  });

  test("the lead drops one item and approves the rest in one step", async ({ browser }, testInfo) => {
    const page = await lead.newPage();
    await page.goto("/reviewer?lang=kln-nandi");
    await page.getByRole("link", { name: "Sign off lessons" }).click();
    await page.waitForURL((u) => u.pathname === "/reviewer/lessons");
    await expect(page.getByRole("heading", { level: 1, name: "Lesson sign-off" })).toBeVisible();
    await expect(page.getByText(/^\d+ of \d+ lessons signed$/)).toBeVisible();
    await page.getByRole("link", { name: /^Waiting \(\d+\)$/ }).click();
    await page.waitForURL((u) => u.searchParams.get("show") === "pending");
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      await expectNoAxeViolations(page);
    }

    const before = (await (await page.request.get(`/api/v1/reviewer/lessons/${lessonId}`)).json()) as Lesson;
    const waiting = before.items.filter((i) => i.task_id);
    expect(waiting.length).toBeGreaterThanOrEqual(3);
    await page.locator(`li[data-lesson-id="${lessonId}"]`).getByRole("link", { name: /^Review lesson / }).click();
    await page.waitForURL((u) => u.pathname === `/reviewer/lessons/${lessonId}`);
    await expect(page.getByRole("article")).toHaveCount(before.items.length);
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      await expectNoAxeViolations(page);
    }

    const first = page.getByRole("article").first();
    const approve = page.getByRole("button", { name: `Approve lesson (${waiting.length - 1} items)` });
    // Clicked until hydrated (before that the radio does nothing).
    await expect(async () => {
      await first.getByRole("radio", { name: "Drop" }).check();
      await expect(approve).toBeVisible({ timeout: 1_000 });
    }).toPass({ timeout: 20_000 });
    await first.getByRole("checkbox", { name: "Unnatural" }).check();
    await approve.click();
    await expect(page.getByRole("heading", { name: "Sign off this lesson?" })).toBeFocused();
    await expect(page.locator("[data-signoff-summary]")).toHaveText(new RegExp(`^${waiting.length - 1} items approved with your signature, 1 item rejected\\.`));
    await expectNoAxeViolations(page);
    await page.getByRole("button", { name: "Yes, sign off" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Lesson signed:" })).toHaveText(
      new RegExp(`^Lesson signed: ${waiting.length - 1} items verified, 1 item rejected\\.`),
    );
    await expect(page.getByRole("heading", { name: "Lesson signed" })).toBeFocused();
    await expectNoAxeViolations(page);

    // Learners now get exactly the kept items (their words are verified).
    const guest = await browser.newContext({ baseURL: testInfo.project.use.baseURL });
    await guest.request.post("/api/v1/session/guest");
    const served = (await (await guest.request.get(`/api/v1/lessons/${lessonId}`)).json()) as { items: Array<{ id: string }> };
    const ids = served.items.map((i) => i.id);
    expect(ids).not.toContain(waiting[0]!.item.id);
    for (const w of waiting.slice(1)) expect(ids).toContain(w.item.id);
    await guest.close();

    // The list counts it as signed.
    await page.goto("/reviewer/lessons?lang=kln-nandi");
    await expect(page.locator(`li[data-lesson-id="${lessonId}"]`)).toContainText("Signed");
    await page.close();
  });
});
