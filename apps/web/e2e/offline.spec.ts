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
import { SW, current, enrolGuest, expectNoAxeViolations, feedback, optionTexts, player, signIn } from "./helpers";

// Copy from app/lesson/[id]/LessonPlayer.tsx (OFFLINE_NOTE, OFFLINE_DONE_COPY, SYNCED_COPY).
const OFFLINE_NOTE = "Saved offline. We'll check it when you're back online.";
const OFFLINE_DONE = "Your answers are saved on this device. We'll check them and update your progress when you're back online.";
const SYNCED = "You're back online. Your answers are checked and your progress is saved.";
const LESSON = "sw.u01.l01";
const ITEMS = 9;

/** Opens the lesson online and waits until the service worker has cached it. */
async function openCachedLesson(page: Page, { guest = true }: { guest?: boolean } = {}): Promise<void> {
  if (guest) await enrolGuest(page, "sw");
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
    // Only attempts the server answered: tries made while offline fail before reaching it.
    page.on("response", async (r) => {
      if (r.request().method() !== "POST" || !r.url().endsWith("/api/v1/attempts")) return;
      attemptPosts.push(r.request().postDataJSON() as Record<string, unknown>);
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
      expect(Object.keys(body).sort()).toEqual(["answer", "client", "client_ts", "context", "hints_used", "idempotency_key", "item_id", "item_revision", "latency_ms"]);
      // M7-03: labelled for the product analytics (answer_checked with client offline_sync).
      expect(body.client).toBe("offline_sync");
    }
    expect(new Set(attemptPosts.map((b) => b.idempotency_key)).size).toBe(ITEMS);
    await expect.poll(() => attemptResponses.length).toBe(ITEMS);
    expect(attemptResponses.every((r) => r.status === 200 && r.verdict === "correct")).toBe(true);

    // A second sync of the same queue (a retry after a lost response) logs nothing new: the
    // server replays each verdict. Had it logged them again, they'd be an unfinished run after the
    // completion, and GET /lessons/{id} would offer to resume it.
    const csrf = (await page.context().cookies()).find((c) => c.name === "tamka_csrf")!.value;
    for (const body of attemptPosts) {
      const again = await page.request.post("/api/v1/attempts", { headers: { "X-CSRF-Token": csrf }, data: body });
      expect(again.status()).toBe(200);
      expect(((await again.json()) as { verdict: string }).verdict).toBe("correct");
    }
    const replayed = (await (await page.request.get(`/api/v1/lessons/${LESSON}`)).json()) as { resume?: unknown };
    expect(replayed.resume).toBeUndefined();
    // The same key with another answer is refused.
    const first = attemptPosts[0]!;
    const changed = await page.request.post("/api/v1/attempts", {
      headers: { "X-CSRF-Token": csrf },
      // A valid answer, just not the one logged under this key.
      data: { ...first, answer: "choice" in (first.answer as object) ? { choice: (first.answer as { choice: number }).choice === 0 ? 1 : 0 } : { text: "x" } },
    });
    expect(changed.status()).toBe(409);
    expect(((await changed.json()) as { error: { code: string } }).error.code).toBe("idempotency_key_reused");

    // The server has the lesson as done.
    const path = (await (await page.request.get("/api/v1/courses/sw/path")).json()) as { units: Array<{ lessons: Array<{ id: string; state: string }> }> };
    expect(path.units.flatMap((u) => u.lessons).find((l) => l.id === LESSON)?.state).toBe("done");

    // The summary shows the server's numbers.
    await page.getByRole("link", { name: "See your results", exact: true }).click();
    await page.waitForURL(`**/lesson/${LESSON}/done`);
    await expect(page.getByText("+24", { exact: true })).toBeVisible();
    await expect(page.getByText("100%", { exact: true })).toBeVisible();
  });
});

test.describe("signing out on a shared device (owner decision 2026-11-23)", () => {
  test("unsynced answers are confirmed before discarding; sign-out clears the queue and the lesson caches", async ({ browser }, testInfo) => {
    const email = `e2e-signout-${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
    const context = await signIn(browser, email, testInfo);
    const page = await context.newPage();
    const csrf = (await context.cookies()).find((c) => c.name === "tamka_csrf")!.value;
    const enrol = await page.request.post("/api/v1/enrolments", {
      headers: { "X-CSRF-Token": csrf },
      data: { lang: "sw", goal: "family", daily_min: 10, level: "new", timezone: "Africa/Nairobi" },
    });
    expect(enrol.ok()).toBe(true);
    await openCachedLesson(page, { guest: false });

    // One answer queued offline.
    await context.setOffline(true);
    await answer(page);
    await expect(feedback(page)).toContainText(OFFLINE_NOTE);
    await context.setOffline(false);
    // The server is reachable but can't take answers right now, so the queue can't empty.
    await page.route("**/api/v1/attempts", (route) =>
      route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ error: { code: "internal_error", message: "down" } }) }),
    );

    await page.goto("/learn");
    const signOut = page.getByRole("button", { name: "Sign out", exact: true });
    await expect(page.getByText(`Signed in as ${email}`, { exact: true })).toBeVisible();
    await signOut.click();
    const dialog = page.getByRole("alertdialog", { name: "Sign out and discard 1 unsynced answer?" });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Stay signed in" })).toBeFocused();
    await expectNoAxeViolations(page, '[role="alertdialog"]');

    // Escape keeps the answer: still signed in, focus back on the button, said in the live region.
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(signOut).toBeFocused();
    await expect(page.getByText("You're still signed in. Your saved answers will be sent when you're back online.")).toBeVisible();
    expect(await queueLength(page)).toBe(1);

    await signOut.click();
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: "Sign out and discard" }).click();
    await page.waitForURL((url) => url.pathname === "/");

    expect((await page.request.get("/api/v1/me")).status()).toBe(401);
    expect(await queueLength(page)).toBe(0);
    const cached = await page.evaluate(
      async (lesson) => ({
        names: (await caches.keys()).filter((n) => /^tamka-(pages|api|audio)-/.test(n)),
        page: (await caches.match(`/lesson/${lesson}`)) !== undefined,
        key: (await caches.match(`/api/v1/lessons/${lesson}?offline=1`)) !== undefined,
      }),
      LESSON,
    );
    expect(cached).toEqual({ names: [], page: false, key: false });
    await context.close();
  });
});

/** Entries in the offline queue (IndexedDB `tamka-offline` → `queue`). */
async function queueLength(page: Page): Promise<number> {
  return page.evaluate(
    () =>
      new Promise<number>((resolve, reject) => {
        const open = indexedDB.open("tamka-offline", 1);
        open.onupgradeneeded = () => open.result.createObjectStore("queue", { keyPath: "id", autoIncrement: true });
        open.onerror = () => reject(open.error);
        open.onsuccess = () => {
          const req = open.result.transaction("queue", "readonly").objectStore("queue").count();
          req.onsuccess = () => {
            open.result.close();
            resolve(req.result);
          };
          req.onerror = () => reject(req.error);
        };
      }),
  );
}
