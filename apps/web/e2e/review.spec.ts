/**
 * Review e2e (M4-02 session, M4-03 hub and counts) against the real API, database and content.
 *
 * A guest finishes Kiswahili Lesson 1 (which creates cards), then the dev CLI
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
  due_tomorrow: number;
  due_week: number;
  words: Array<{ lexeme: { id: string; text: string; gloss_en: string }; retrievability: number; strength: string; due: string }>;
}

const words = (n: number) => `${n} ${n === 1 ? "word" : "words"}`;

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

  // 1. Learn some words: lesson 1 creates a card per word.
  await enrolGuest(page, "sw");
  await page.goto("/lesson/sw.u01.l01");
  for (let i = 0; i < 9; i++) await answerByKeyboard(page, SW);
  await page.waitForURL("**/lesson/sw.u01.l01/done");

  // 2. Make them due.
  const me = (await (await page.request.get("/api/v1/me")).json()) as { id: string };
  ageCards(me.id, 30);
  const before = await summary(page);
  const n = before.due_now;
  expect(n).toBeGreaterThan(0);

  // 3. The hub: counts equal the API's.
  await page.goto("/review?lang=sw");
  await expect(page.getByRole("heading", { level: 1, name: `${words(n)} ${n === 1 ? "is" : "are"} fading`, exact: true })).toBeVisible();
  const nav = page.getByRole("navigation", { name: "App", exact: true });
  await expect(nav.getByRole("link", { name: `Review, ${n} due`, exact: true })).toBeVisible();
  await expect(nav.getByRole("link", { name: `Review, ${n} due`, exact: true })).toHaveAttribute("aria-current", "page");
  const list = page.getByRole("list", { name: "Words due now", exact: true });
  await expect(list.getByRole("listitem")).toHaveCount(Math.min(n, 5));
  await expect(list.getByRole("listitem").first()).toContainText(before.words[0]!.lexeme.text);
  if (n > 5) await expect(page.getByText(`+ ${n - 5} more`, { exact: true })).toBeVisible();
  const tiles = page.locator("dl").filter({ hasText: "Tomorrow" });
  await expect(tiles).toContainText(`Tomorrow${words(before.due_tomorrow)}`);
  await expect(tiles).toContainText(`This week${words(before.due_week)}`);

  // "Why now?": the chart for the weakest due word, with its text alternative.
  await expect(page.getByRole("heading", { level: 2, name: `Why now? Your memory of “${before.words[0]!.lexeme.text}”`, exact: true })).toBeVisible();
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
