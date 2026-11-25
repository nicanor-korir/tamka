/**
 * M7-03 observability, end to end: a guest finishes a lesson and the admin's Usage page counts it
 * as started and completed; a browser error report (through the layout's global handler) shows on
 * the Errors page, scrubbed. axe in light and dark on both pages. The API's metrics can't be
 * reached through the site.
 */
import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { SW, completeLessonViaApi, enrolGuest, expectNoAxeViolations, grantAdmin, signIn } from "./helpers";

const LESSON = "sw.u01.l01";

interface LessonRow {
  lesson_id: string;
  started: number;
  completed: number;
}

async function axeBothThemes(page: Page) {
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    await expectNoAxeViolations(page);
  }
  await page.emulateMedia({ colorScheme: "light" });
}

/** This lesson's started and completed counts over the last 7 days, from the admin API. */
async function lessonCounts(page: Page): Promise<{ started: number; completed: number }> {
  const res = await page.request.get("/api/v1/admin/usage?days=7");
  expect(res.ok(), await res.text()).toBe(true);
  const row = ((await res.json()) as { by_lesson: LessonRow[] }).by_lesson.find((r) => r.lesson_id === LESSON);
  return { started: row?.started ?? 0, completed: row?.completed ?? 0 };
}

const adminEmail = (testInfo: TestInfo, what: string) => `e2e-${what}-admin-${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;

/** Letters only: digits and ids are scrubbed from stored messages. */
const marker = (testInfo: TestInfo) => `obs${String.fromCharCode(97 + (testInfo.workerIndex % 26))}${Math.random().toString(36).replace(/[^a-z]/g, "").slice(0, 8)}`;

test.describe("M7-03 observability", () => {
  // Sign-in, a whole lesson and first compiles of the console pages under `next dev`.
  test.describe.configure({ timeout: 120_000 });

  test("a finished lesson shows on /admin/usage", async ({ browser, page }, testInfo) => {
    const admin = adminEmail(testInfo, "usage");
    grantAdmin(admin);
    const context = await signIn(browser, admin, testInfo);
    try {
      const desk = await context.newPage();
      const before = await lessonCounts(desk);

      // A guest does the lesson, as the player does it (the server emits the events).
      await enrolGuest(page);
      await completeLessonViaApi(page, LESSON, SW);
      const after = await lessonCounts(desk);
      expect(after.started).toBeGreaterThanOrEqual(before.started + 1);
      expect(after.completed).toBeGreaterThanOrEqual(before.completed + 1);

      await desk.goto("/admin/usage");
      await expect(desk.getByRole("heading", { level: 1, name: "Usage" })).toBeVisible();
      await expect(desk.getByRole("navigation", { name: "Admin console" }).getByRole("link", { name: "Usage", exact: true })).toHaveAttribute("aria-current", "page");
      const row = desk.getByRole("table", { name: "The most started lessons and how many were completed" }).locator(`tr[data-lesson="${LESSON}"]`);
      await expect(row).toBeVisible();
      const cells = row.getByRole("cell");
      expect(Number(await cells.nth(1).textContent())).toBeGreaterThanOrEqual(1);
      expect(Number(await cells.nth(2).textContent())).toBeGreaterThanOrEqual(1);
      await expect(desk.getByRole("table", { name: "Requests per route" })).toContainText("/v1/attempts");
      await expect(desk.getByRole("link", { name: "Last 30 days" })).toHaveAttribute("href", "/admin/usage?days=30");
      await axeBothThemes(desk);
    } finally {
      await context.close();
    }
  });

  test("a browser error shows on /admin/errors, scrubbed", async ({ browser }, testInfo) => {
    const admin = adminEmail(testInfo, "errors");
    grantAdmin(admin);
    const context = await signIn(browser, admin, testInfo);
    try {
      const desk = await context.newPage();
      await desk.goto("/admin/errors?source=web");
      await expect(desk.getByRole("heading", { level: 1, name: "Errors" })).toBeVisible();

      // Reported the way the error boundary does it: the layout's inline handler, sendBeacon.
      const tag = marker(testInfo);
      await desk.evaluate((m) => {
        const report = (window as unknown as { __tamkaReportError: (kind: string, message: string) => void }).__tamkaReportError;
        report("render", `E2E ${m} failed for wanjiru@example.com`);
      }, tag);
      await expect
        .poll(
          async () => {
            const res = await desk.request.get("/api/v1/admin/errors?source=web");
            const groups = ((await res.json()) as { groups: Array<{ message: string }> }).groups;
            return groups.some((g) => g.message.includes(tag));
          },
          { timeout: 15_000 },
        )
        .toBe(true);

      await desk.reload();
      await expect(desk.getByRole("navigation", { name: "Where" }).getByRole("link", { name: "Browser", exact: true })).toHaveAttribute("aria-current", "page");
      const group = desk.getByRole("row").filter({ hasText: tag });
      await expect(group).toHaveCount(1);
      await expect(group).toContainText(`E2E ${tag} failed for [email]`);
      await expect(group).toContainText("/admin/errors");
      await expect(desk.locator("main")).not.toContainText("wanjiru@example.com");
      await axeBothThemes(desk);
    } finally {
      await context.close();
    }
  });

  test("the API's metrics are not reachable through the site", async ({ page }) => {
    for (const path of ["/api/metrics", "/metrics"]) {
      const res = await page.request.get(path);
      expect(res.status(), path).toBe(404);
      expect(await res.text(), path).not.toContain("tamka_http_requests_total");
    }
  });
});
