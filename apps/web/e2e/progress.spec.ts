/**
 * M8-02 Progress: finish a lesson in the player, then /progress shows its answers, today's streak
 * day and its words (each linking to its word page). Axe runs on the page with that data.
 */
import { expect, test } from "@playwright/test";
import { SW, answerByKeyboard, enrolGuest, expectNoAxeViolations } from "./helpers";

interface ProgressBody {
  today: string;
  highlights: { streak_days: number; answers: number; accepted: number; words_learned: number };
  units: Array<{ id: string; lessons_total: number; lessons_done: number }>;
  words: Array<{ lexeme: { id: string; text: string } }>;
  words_total: number;
}

test.describe("M8-02: /progress", () => {
  test("after a lesson it shows the answers, the streak and the words", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await enrolGuest(page, "sw");
    await page.goto("/lesson/sw.u01.l01");
    for (let i = 0; i < 9; i++) await answerByKeyboard(page, SW);
    await page.waitForURL("**/lesson/sw.u01.l01/done");

    const res = await page.request.get("/api/v1/me/progress?lang=sw");
    expect(res.ok()).toBe(true);
    const api = (await res.json()) as ProgressBody;
    expect(api.highlights.streak_days).toBe(1);
    expect(api.highlights.answers).toBeGreaterThanOrEqual(9);
    expect(api.highlights.words_learned).toBeGreaterThan(0);

    // From /learn, by the sidebar's Progress link (live now, with the language).
    await page.goto("/learn");
    await page.getByRole("navigation", { name: "App" }).getByRole("link", { name: "Progress", exact: true }).click();
    await page.waitForURL((url) => url.pathname === "/progress" && url.searchParams.get("lang") === "sw");
    await expect(page.getByRole("heading", { level: 1, name: "Your progress" })).toBeVisible();

    // The attempt: every answer counted; the streak: today is a practised day.
    await expect(page.locator('[data-tile="streak"]')).toContainText("1 day");
    await expect(page.locator('[data-tile="accuracy"]')).toContainText(`of ${api.highlights.answers} answers in Kiswahili`);
    await expect(page.locator('[data-tile="words"]')).toContainText(String(api.highlights.words_learned));
    const today = page.locator(`[data-date="${api.today}"]`);
    await expect(today).toHaveAttribute("data-today", "true");
    await expect(today).toHaveAttribute("data-state", /^(practised|goal)$/);
    await expect(page.getByRole("table", { name: /Your practice in/ })).toContainText(", today: ");

    // Units: lesson 1 of unit 1 done.
    const unit = api.units[0]!;
    expect(unit.lessons_done).toBe(1);
    await expect(page.getByRole("heading", { level: 3, name: "Unit 1 · Greetings" })).toBeVisible();
    await expect(page.getByText(`1 of ${unit.lessons_total} lessons`, { exact: true })).toBeVisible();

    // The words: the lesson's words, weakest first, each a link to its word page.
    const table = page.getByRole("table", { name: /Your Kiswahili words, weakest first/ });
    await expect(table.getByRole("row")).toHaveCount(Math.min(api.words_total, 20) + 1);
    const first = api.words[0]!.lexeme;
    const link = table.getByRole("link", { name: first.text, exact: true });
    await expect(link).toHaveAttribute("href", `/lexicon/${first.id}`);

    await expectNoAxeViolations(page);

    // Sorting is a link (no JS needed); the table keeps every word.
    await table.getByRole("link", { name: "Word", exact: true }).click();
    await page.waitForURL((url) => url.searchParams.get("sort") === "word");
    await expect(page.getByRole("table", { name: /Your Kiswahili words, A to Z/ }).getByRole("row")).toHaveCount(Math.min(api.words_total, 20) + 1);

    await page.getByRole("table", { name: /Your Kiswahili words/ }).getByRole("link", { name: first.text, exact: true }).click();
    await page.waitForURL(`**/lexicon/${first.id}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });

  test("on a phone there's no Progress tab: the streak on /learn leads there", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await enrolGuest(page, "sw");
    await page.goto("/learn");
    const tabs = page.getByRole("navigation", { name: "Tabs" });
    await expect(tabs).toBeVisible();
    await expect(tabs.getByRole("link", { name: "Progress" })).toHaveCount(0);
    await page.getByRole("link", { name: /^Your progress:/ }).click();
    await page.waitForURL((url) => url.pathname === "/progress");
    // A brand-new learner: one next step, and it's the first lesson.
    const start = page.getByRole("region", { name: "Your progress starts with your first lesson" });
    await expect(start.getByRole("link", { name: /^Start lesson/ })).toHaveAttribute("href", "/lesson/sw.u01.l01");
  });

  test("without a session it goes to onboarding", async ({ page }) => {
    await page.goto("/progress");
    await page.waitForURL((url) => url.pathname === "/start");
  });
});
