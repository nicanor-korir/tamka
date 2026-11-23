/**
 * M7-02 offline e2e (AC: "Offline e2e can finish a cached lesson").
 *
 * A guest opens Kiswahili Unit 1 Lesson 1 online: the service worker installs and the player has
 * it cache the lesson (page, scripts, the ?offline=1 answer key, audio) and marks
 * `main[data-offline-ready]`. Then the browser goes offline and the learner finishes the lesson:
 * every answer is graded provisionally on the device, says so, and is queued in IndexedDB. Back
 * online, the queue syncs: the server re-grades every attempt (CLAUDE.md rule 8) and completes
 * the lesson, and its numbers are the ones shown.
 *
 * The service worker only registers in `next dev` with NEXT_PUBLIC_ENABLE_SW=1, which
 * playwright.config.ts sets for the web server it starts. When reusing a local dev server started
 * without it, these tests skip (in CI they never skip).
 */
import { expect, test, type Page } from "@playwright/test";
import { SW, current, enrolGuest, feedback, optionTexts, player } from "./helpers";

// Copy from app/lesson/[id]/LessonPlayer.tsx (OFFLINE_NOTE, OFFLINE_DONE_COPY, SYNCED_COPY).
const OFFLINE_NOTE = "Saved offline. We'll check it when you're back online.";
const OFFLINE_DONE = "Your answers are saved on this device. We'll check them and update your progress when you're back online.";
const SYNCED = "You're back online. Your answers are checked and your progress is saved.";
const LESSON = "sw.u01.l01";
const ITEMS = 9;

/** Opens the lesson online and waits until the service worker has cached it. */
async function openCachedLesson(page: Page): Promise<void> {
  await enrolGuest(page, "sw");
  await page.goto(`/lesson/${LESSON}`);
  await current(page);
  const hasWorker = await page.evaluate(async () => {
    if (!("serviceWorker" in navigator)) return false;
    // Registration happens after `load`; give it a moment.
    for (let i = 0; i < 50; i++) {
      if (await navigator.serviceWorker.getRegistration()) return true;
      await new Promise((r) => setTimeout(r, 100));
    }
    return false;
  });
  test.skip(!hasWorker && !process.env.CI, "start `next dev` with NEXT_PUBLIC_ENABLE_SW=1 to run the offline e2e");
  expect(hasWorker, "the service worker registered (NEXT_PUBLIC_ENABLE_SW=1)").toBe(true);
  await expect(player(page)).toHaveAttribute("data-offline-ready", "true", { timeout: 30_000 });
  const cached = await page.evaluate(
    async (lesson) => ({
      page: (await caches.match(`/lesson/${lesson}`)) !== undefined,
      key: (await caches.match(`/api/v1/lessons/${lesson}?offline=1`)) !== undefined,
    }),
    LESSON,
  );
  expect(cached).toEqual({ page: true, key: true });
}

/** Answers the current item correctly by keyboard (answers from content/, like helpers.answerByKeyboard). */
async function answer(page: Page): Promise<void> {
  const { id, type } = await current(page);
  const item = SW.get(id)!.answer;
  if (type === "choose_meaning" || type === "choose_target") {
    const index = (await optionTexts(page)).indexOf(item.options![item.correct!]!);
    expect(index).toBeGreaterThanOrEqual(0);
    await page.keyboard.press(String(index + 1));
  } else if (type === "listen_type") {
    await expect(page.getByLabel("Your answer", { exact: true })).toBeFocused();
    await page.keyboard.type(item.accepted![0]!);
  } else if (type === "match_pairs") {
    const left = await page.locator('[data-side="left"] [data-text]').allTextContents();
    const right = await page.locator('[data-side="right"] [data-text]').allTextContents();
    for (const [l, r] of item.pairs!) {
      await page.keyboard.press(String(left.indexOf(l) + 1));
      await page.keyboard.press(String(left.length + right.indexOf(r) + 1));
    }
  } else {
    throw new Error(`unexpected item type ${type}`);
  }
  await expect(page.getByRole("button", { name: "Check", exact: true })).toBeEnabled();
  await page.keyboard.press("Enter");
}

test.describe("offline lesson (M7-02)", () => {
  test("a cached lesson is finished offline, then the server re-grades it and completes it", async ({ page, context }) => {
    await openCachedLesson(page);

    const attemptPosts: Array<Record<string, unknown>> = [];
    const attemptResponses: Array<{ status: number; verdict?: string }> = [];
    page.on("request", (r) => {
      if (r.method() === "POST" && r.url().endsWith("/api/v1/attempts")) attemptPosts.push(r.postDataJSON() as Record<string, unknown>);
    });
    page.on("response", async (r) => {
      if (r.request().method() !== "POST" || !r.url().endsWith("/api/v1/attempts")) return;
      const body = (await r.json().catch(() => ({}))) as { verdict?: string };
      attemptResponses.push({ status: r.status(), verdict: body.verdict });
    });

    await context.setOffline(true);
    for (let i = 0; i < ITEMS; i++) {
      await answer(page);
      // The provisional verdict, with the honest note in the same live region (role="status").
      await expect(feedback(page)).toContainText(OFFLINE_NOTE);
      await expect(feedback(page)).not.toContainText("Not quite");
      await page.keyboard.press("Enter");
      await expect(page.locator(".tk-feedback")).toHaveCount(0);
    }

    await expect(page.getByRole("heading", { level: 1, name: "Lesson finished", exact: true })).toBeVisible();
    await expect(page.getByText(OFFLINE_DONE, { exact: true })).toBeVisible();
    // Nothing reached the server while offline, and no numbers are invented.
    expect(attemptResponses).toEqual([]);
    await expect(page.locator("main")).not.toContainText(/XP|\+\d+|\d+%/);

    const completed = page.waitForResponse((r) => r.request().method() === "POST" && r.url().endsWith(`/api/v1/lessons/${LESSON}/complete`));
    await context.setOffline(false);
    // Chromium fires `online` when emulation ends; dispatch it too so the test doesn't depend on that.
    await page.evaluate(() => window.dispatchEvent(new Event("online")));

    const completion = await completed;
    expect(completion.status()).toBe(200);
    // docs/05: 10 + 1 per accepted answer (9) + 5 for all right first time.
    expect(await completion.json()).toMatchObject({ xp: 24, accuracy: 1 });
    await expect(page.getByText(SYNCED, { exact: true })).toBeVisible();

    // Every queued attempt went to the server as a raw answer, and the server graded each one.
    expect(attemptPosts).toHaveLength(ITEMS);
    for (const body of attemptPosts) {
      expect(Object.keys(body).sort()).toEqual(["answer", "client_ts", "context", "hints_used", "item_id", "item_revision", "latency_ms"]);
    }
    await expect.poll(() => attemptResponses.length).toBe(ITEMS);
    expect(attemptResponses.every((r) => r.status === 200 && r.verdict === "correct")).toBe(true);

    // The server has the lesson as done.
    const path = (await (await page.request.get("/api/v1/courses/sw/path")).json()) as { units: Array<{ lessons: Array<{ id: string; state: string }> }> };
    expect(path.units.flatMap((u) => u.lessons).find((l) => l.id === LESSON)?.state).toBe("done");

    // The summary shows the server's numbers.
    await page.getByRole("link", { name: "See your results", exact: true }).click();
    await page.waitForURL(`**/lesson/${LESSON}/done`);
    await expect(page.getByText("+24", { exact: true })).toBeVisible();
    await expect(page.getByText("100%", { exact: true })).toBeVisible();
  });

  test("the cached lesson reopens offline and can be answered", async ({ page, context }) => {
    await openCachedLesson(page);
    await context.setOffline(true);
    // The page, its scripts and the answer key come from the service worker's caches.
    await page.reload();
    await current(page);
    await answer(page);
    await expect(feedback(page)).toContainText(OFFLINE_NOTE);
    await context.setOffline(false);
  });
});
