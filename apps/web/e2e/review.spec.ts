/**
 * Review e2e (M4-02 session, M4-03 hub and counts) against the real API, database and content.
 *
 * A guest finishes Kiswahili Lesson 1 (completing it creates the cards; owner decision 2026-11-23:
 * an unfinished lesson creates none, and reopening it resumes), then the dev CLI
 * `tamka.dev.age_cards` moves the guest's reviews 30 days into the past so the cards fall due (a
 * browser test can't wait days; the CLI refuses to run in staging/production). The test knows the
 * answers from content/ (the source of truth), as in lesson.spec.ts.
 */
import { execFileSync } from "node:child_process";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { SW, answerByKeyboard, current, enrolGuest, expectNoAxeViolations, itemsOf } from "./helpers";

/** Review items can come from any Kiswahili unit that practises a due word. */
const SW_ALL = new Map([...SW, ...itemsOf("sw/unit-02-market.json")]);

interface Summary {
  due_now: number;
  due_fading: number;
  due_learning: number;
  due_tomorrow: number;
  due_week: number;
  words: Array<{ lexeme: { id: string; text: string; gloss_en: string }; retrievability: number; strength: string; state: string; due: string }>;
}

const words = (n: number) => `${n} ${n === 1 ? "word" : "words"}`;

/**
 * The hero headline for the API's counts (docs/08 → Review hub): only review-state cards fade, and
 * any number in it is due_now, the nav badge's number (owner decision 2026-11-23).
 */
const headline = (s: Summary) =>
  s.due_fading === 0 ? "Still learning: practise again" : s.due_learning === 0 ? `${words(s.due_now)} ${s.due_now === 1 ? "is" : "are"} fading` : `${words(s.due_now)} to review`;

/** "N fading · M still learning", a zero part left out. */
const breakdown = (s: Summary) =>
  [s.due_fading > 0 ? `${s.due_fading} fading` : "", s.due_learning > 0 ? `${s.due_learning} still learning` : ""].filter(Boolean).join(" · ");

/** Due words of one group, weakest first (the API's order). */
const dueOf = (s: Summary, group: "fading" | "learning") =>
  s.words.filter((w) => Date.parse(w.due) <= Date.now() && (group === "fading") === (w.state === "review"));

/** Every count on the hub equals the API's: headline, breakdown, nav, each group's list and "+ N more", tiles. */
async function expectHubCounts(page: Page, s: Summary): Promise<void> {
  const n = s.due_now;
  expect(n).toBe(s.due_fading + s.due_learning);
  await expect(page.getByRole("heading", { level: 1, name: headline(s), exact: true })).toBeVisible();
  await expect(page.locator("#hub-title + p")).toHaveText(breakdown(s));
  const nav = page.getByRole("navigation", { name: "App", exact: true });
  await expect(nav.getByRole("link", { name: `Review, ${n} due`, exact: true })).toBeVisible();
  await expect(nav.getByRole("link", { name: `Review, ${n} due`, exact: true })).toHaveAttribute("aria-current", "page");
  for (const [group, title, count] of [
    ["fading", "Fading", s.due_fading],
    ["learning", "Still learning", s.due_learning],
  ] as const) {
    const list = page.getByRole("list", { name: `${title} (${count})`, exact: true });
    if (count === 0) {
      await expect(page.getByRole("list", { name: new RegExp(`^${title} \\(`) })).toHaveCount(0);
      continue;
    }
    await expect(list.getByRole("listitem")).toHaveCount(Math.min(count, 5));
    await expect(list.getByRole("listitem").first()).toContainText(dueOf(s, group)[0]!.lexeme.text);
    const more = `+ ${count - 5} more ${group === "fading" ? "fading" : "still learning"}`;
    if (count > 5) await expect(page.getByText(more, { exact: true })).toBeVisible();
  }
  const tiles = page.locator("dl").filter({ hasText: "Tomorrow" });
  await expect(tiles).toContainText(`Tomorrow${words(s.due_tomorrow)}`);
  await expect(tiles).toContainText(`This week${words(s.due_week)}`);
}

async function summary(page: Page): Promise<Summary> {
  const res = await page.request.get("/api/v1/reviews/summary?lang=sw");
  expect(res.ok()).toBe(true);
  return (await res.json()) as Summary;
}

/** Runs the dev CLI against the same database as the API (DATABASE_URL is inherited). */
function ageCards(learnerId: string, days: number): void {
  const out = execFileSync("uv", ["--directory", path.resolve(__dirname, "../../api"), "run", "python", "-m", "tamka.dev.age_cards", learnerId, String(days)], {
    env: { ...process.env, ENV: process.env.ENV ?? "test" },
    encoding: "utf8",
  });
  expect(out).toMatch(/aged [1-9]\d* cards/);
}

async function axeInBothThemes(page: Page, ready: () => Promise<unknown>): Promise<void> {
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("data-theme", colorScheme);
    await ready();
    await expectNoAxeViolations(page);
  }
  await page.emulateMedia({ colorScheme: "light" });
}

test("a guest's words come due, the hub shows the API's counts, and a review moves them later", async ({ page }) => {
  test.setTimeout(240_000);

  // 1. Learn some words: lesson 1 creates a card per word. e2e answers in under 2 s, which FSRS
  // rates Easy (a new card goes straight to the review state), so item 6 ("Habari ya asubuhi", the
  // only item with that word) is answered slowly: Good keeps its card in a learning step. Cards are
  // written when the lesson is completed, rated by each word's first answer in it (owner decision
  // 2026-11-23), so that word's only answer (Good) decides.
  await enrolGuest(page, "sw");
  await page.goto("/lesson/sw.u01.l01");
  for (let i = 0; i < 9; i++) {
    const { id } = await current(page);
    await answerByKeyboard(page, SW, { slow: id === "sw.u01.l01.i06" });
  }
  await page.waitForURL("**/lesson/sw.u01.l01/done");
  const learned = await summary(page);
  expect(learned.words.length).toBeGreaterThan(0);

  // 2. Half an hour later: the slowly answered word is due (a learning step) but nothing is
  // fading; the words answered fast graduated and aren't due for days. (The bug was "N words are fading".)
  const me = (await (await page.request.get("/api/v1/me")).json()) as { id: string };
  ageCards(me.id, 0.02);
  const soon = await summary(page);
  expect(soon.due_fading).toBe(0);
  expect(soon.due_learning).toBeGreaterThan(0);
  await page.goto("/review?lang=sw");
  await expectHubCounts(page, soon);
  await expect(page.getByText(/fading/)).toHaveCount(0);
  const learningWord = dueOf(soon, "learning")[0]!.lexeme.text;
  await expect(page.getByRole("heading", { level: 2, name: `Why now? Your memory of “${learningWord}”`, exact: true })).toBeVisible();
  await expect(page.getByRole("figure").locator("figcaption")).toContainText("Still learning:");
  await expect(page.getByRole("figure").locator("figcaption")).toContainText("predicts the next review in about");

  // 3. A month later every word is due: graduated words are fading, the slow one still learning.
  // The headline number is the total (the nav badge's), the breakdown line splits it.
  ageCards(me.id, 30);
  const before = await summary(page);
  const n = before.due_now;
  expect(n).toBe(learned.words.length);
  expect(before.due_fading).toBeGreaterThan(0);
  await page.goto("/review?lang=sw");
  await expectHubCounts(page, before);

  // "Why now?": the chart for the weakest fading word, with its text alternative.
  const first = dueOf(before, "fading")[0]!.lexeme.text;
  await expect(page.getByRole("heading", { level: 2, name: `Why now? Your memory of “${first}”`, exact: true })).toBeVisible();
  const figure = page.getByRole("figure");
  await expect(figure.getByRole("img")).toBeVisible();
  await expect(figure.locator("figcaption")).toContainText("chance you'd recall it now");
  await expect(figure.locator("figcaption")).toContainText("so it's due now");

  await axeInBothThemes(page, () => expect(page.getByRole("figure")).toBeVisible());

  // The nav count on /learn agrees too.
  await page.goto("/learn?lang=sw");
  await expect(page.getByRole("navigation", { name: "App", exact: true }).getByRole("link", { name: `Review, ${n} due`, exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Review now", exact: true }).click();
  await page.waitForURL((url) => url.pathname === "/review");

  // 4. The session: the lesson player with review items, answered by keyboard.
  await expect(page.getByRole("button", { name: "Mixed", exact: true })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("link", { name: /^Start review/ }).click();
  await page.waitForURL((url) => url.pathname === "/review/session" && url.searchParams.get("mode") === "mixed");
  await current(page);
  await axeInBothThemes(page, () => current(page));

  const progress = page.getByRole("progressbar", { name: "Review progress", exact: true });
  const total = Number(await progress.getAttribute("aria-valuemax"));
  expect(total).toBe(Math.min(n, 20));
  const attempts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/api/v1/attempts")) attempts.push(String((r.postDataJSON() as { context?: string }).context));
  });
  const complete = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/api/v1/reviews/complete"));
  for (let i = 0; i < total; i++) await answerByKeyboard(page, SW_ALL);
  const body = (await complete).postDataJSON() as Record<string, unknown>;
  expect(Object.keys(body).sort()).toEqual(["duration_ms", "review_session_id"]);
  expect(attempts).toHaveLength(total);
  expect(new Set(attempts)).toEqual(new Set(["review"]));

  // 5. Review done.
  await expect(page.getByRole("heading", { level: 1, name: "Review done", exact: true })).toBeVisible();
  await expect(page.getByText("Reviewed", { exact: true }).locator("xpath=following-sibling::dd")).toHaveText(String(total));
  await expect(page.getByText("100%", { exact: true })).toBeVisible();
  await expect(page.getByText("Nothing else is due. Your words are safe for now.", { exact: true })).toBeVisible();
  await expectNoAxeViolations(page);

  // 6. Nothing due now, and every reviewed word's due date moved later.
  const after = await summary(page);
  expect(after.due_now).toBe(0);
  const dueAfter = new Map(after.words.map((w) => [w.lexeme.id, Date.parse(w.due)]));
  for (const w of before.words) {
    expect(dueAfter.get(w.lexeme.id)!, w.lexeme.id).toBeGreaterThan(Date.parse(w.due));
    expect(dueAfter.get(w.lexeme.id)!, w.lexeme.id).toBeGreaterThan(Date.now());
  }

  await page.getByRole("link", { name: "Continue", exact: true }).click();
  await page.waitForURL((url) => url.pathname === "/review");
  await expect(page.getByRole("heading", { level: 1, name: "Nothing to review right now", exact: true })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "App", exact: true }).getByRole("link", { name: "Review", exact: true })).toBeVisible();
  await axeInBothThemes(page, () => expect(page.getByRole("heading", { level: 1 })).toBeVisible());
});

test("leaving a lesson half-way makes nothing due; reopening it picks up at the next item", async ({ page }) => {
  test.setTimeout(120_000);
  await enrolGuest(page, "sw");
  await page.goto("/lesson/sw.u01.l01");
  const progress = page.getByRole("progressbar", { name: "Lesson progress", exact: true });
  await expect(progress).toHaveAttribute("aria-valuemax", "9");
  for (let i = 0; i < 4; i++) await answerByKeyboard(page, SW);
  const fifth = await current(page);

  // Leave: the answers are logged, but no card exists, so no word is due and the nav has no count.
  await page.goto("/learn?lang=sw");
  await expect(page.getByRole("navigation", { name: "App", exact: true }).getByRole("link", { name: "Review", exact: true })).toBeVisible();
  // No lesson finished yet: one "Start here" card, no review card (design pass item 5).
  await expect(page.getByRole("heading", { level: 2, name: "Start here", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: "No reviews due", exact: true })).toHaveCount(0);
  const left = await summary(page);
  expect([left.due_now, left.words.length]).toEqual([0, 0]);
  await expect(page.getByRole("link", { name: "Saying hello, start lesson", exact: true })).toBeVisible();

  // Reopen: the server resumes the run at item 5, and the progress bar counts the 4 done.
  await page.goto("/lesson/sw.u01.l01");
  await expect(page.getByText("Picking up where you left off: 4 of 9 done.", { exact: true })).toBeVisible();
  await expect(progress).toHaveAttribute("aria-valuenow", "4");
  expect((await current(page)).id).toBe(fifth.id);
  await expectNoAxeViolations(page);
  for (let i = 0; i < 5; i++) await answerByKeyboard(page, SW);
  await page.waitForURL("**/lesson/sw.u01.l01/done");

  // Completed: now the lesson's words have cards.
  const done = await summary(page);
  expect(done.words.length).toBeGreaterThan(0);
});

test("an empty review session says so and goes back to the hub", async ({ page }) => {
  await enrolGuest(page, "sw");
  await page.goto("/review/session?lang=sw&mode=mixed");
  await expect(page.getByRole("heading", { level: 1, name: "Nothing to review right now", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Back to reviews", exact: true }).click();
  await page.waitForURL((url) => url.pathname === "/review");
  await expect(page.getByRole("heading", { level: 1, name: "Nothing to review yet", exact: true })).toBeVisible();
});

test("/review without a session goes to onboarding", async ({ page }) => {
  await page.goto("/review");
  await page.waitForURL((url) => url.pathname === "/start");
});
