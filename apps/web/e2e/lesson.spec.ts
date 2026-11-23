/**
 * Lesson player e2e (M2-04, M2-05, M2-06) against the real API, database and loaded content.
 *
 * The test knows the right answers by reading the course JSON from content/ (the source of
 * truth), never by asking the API: the browser never sees answers before an attempt.
 *
 * Audio: CI has no object storage, so items carry `audio_status` but no `audio_url`. Listening
 * items are only served when their audio is "ready"; CI marks sw/ki listen_type items ready
 * (see .github/workflows/ci.yml) to stand in for the TTS batch. Nothing here plays audio.
 *
 * Gĩkũyũ content is pending_review (owner trust audit, R-01): Gĩkũyũ tests first have a lead native
 * reviewer approve ki.u01.l01 in the e2e database (helpers.ts → approveLesson).
 */
import { expect, test } from "@playwright/test";
import { KI, SW, answerByKeyboard, approveLesson, current, expectNoAxeViolations, feedback, optionTexts } from "./helpers";

for (const viewport of [
  { name: "desktop", size: { width: 1280, height: 800 } },
  { name: "phone", size: { width: 390, height: 844 } },
]) {
  test.describe(`Kiswahili Unit 1, Lesson 1 (${viewport.name})`, () => {
    test.use({ viewport: viewport.size });

    test("a guest completes it by keyboard only and sees the API's numbers", async ({ page }) => {
      await page.goto("/lesson/sw.u01.l01");
      const progress = page.getByRole("progressbar", { name: "Lesson progress", exact: true });
      await expect(progress).toHaveAttribute("aria-valuemax", "9");

      const completeRequest = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/lessons/sw.u01.l01/complete"));
      const types = new Set<string>();
      for (let i = 0; i < 9; i++) types.add(await answerByKeyboard(page, SW));
      // The run is bounded by the server's clock: the lesson_session_id from GET /lessons/{id}.
      const body = (await completeRequest).postDataJSON() as Record<string, unknown>;
      expect(Object.keys(body).sort()).toEqual(["duration_ms", "lesson_session_id"]);
      expect(typeof body.lesson_session_id).toBe("string");
      expect([...types].sort()).toEqual(["choose_meaning", "choose_target", "listen_type", "match_pairs"]);

      await page.waitForURL("**/lesson/sw.u01.l01/done");
      await expect(page.getByRole("heading", { level: 1, name: "Lesson complete", exact: true })).toBeVisible();
      // docs/05: 10 + 1 per accepted answer (9) + 5 for all right first time; accuracy 100%.
      await expect(page.getByText("+24", { exact: true })).toBeVisible();
      await expect(page.getByText("100%", { exact: true })).toBeVisible();
      await expect(page.getByRole("heading", { name: "New words · next review", exact: true })).toBeVisible();
      await expect(page.locator('[lang="sw"]', { hasText: "Habari yako?" })).toBeVisible();
      await expect(page.getByRole("link", { name: "Continue", exact: true })).toBeVisible();
    });
  });
}

test("a wrong answer shows the correct one and comes back at the end", async ({ page }) => {
  await page.goto("/lesson/sw.u01.l01");
  const first = await current(page);
  expect(first.type).toMatch(/^choose_/);
  const item = SW.get(first.id)!;
  const want = item.answer.options![item.answer.correct!]!;
  const texts = await optionTexts(page);
  const wrong = texts.findIndex((t) => t !== want);

  await expect(page.getByRole("button", { name: "Check", exact: true })).toBeDisabled();
  await page.keyboard.press(String(wrong + 1));
  await page.keyboard.press("Enter");
  await expect(feedback(page)).toContainText("Not quite");
  await expect(feedback(page)).toContainText(`Correct answer: ${want}`);
  await expect(feedback(page)).toContainText("It'll come back later in this lesson.");
  await page.keyboard.press("Enter");
  await expect(page.locator(".tk-feedback")).toHaveCount(0);
  expect((await current(page)).id).not.toBe(first.id);
});

test("match pairs: a wrong tap shakes and resets, then all right is correct and not re-queued", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/lesson/sw.u01.l01");
  for (let i = 0; i < 9 && (await current(page)).type !== "match_pairs"; i++) await answerByKeyboard(page, SW);
  const { id } = await current(page);
  const pairs = SW.get(id)!.answer.pairs!;
  const left = await page.locator('[data-side="left"] [data-text]').allTextContents();
  const right = await page.locator('[data-side="right"] [data-text]').allTextContents();
  const keyFor = (l: string, r: string) => [String(left.indexOf(l) + 1), String(left.length + right.indexOf(r) + 1)];
  const tile = (side: string, text: string) => page.locator(`[data-side="${side}"]`, { has: page.locator("[data-text]", { hasText: text }) });

  // One wrong tap: the first left word with the second pair's English.
  const [wl, wr] = keyFor(pairs[0]![0], pairs[1]![1]);
  await page.keyboard.press(wl!);
  await page.keyboard.press(wr!);
  await expect(tile("left", pairs[0]![0])).toHaveAttribute("data-state", "wrong");
  await expect(tile("left", pairs[0]![0])).toContainText("Not this one");
  await expect(page.getByRole("button", { name: "Check", exact: true })).toBeDisabled();

  for (const [l, r] of pairs) {
    const [a, b] = keyFor(l, r);
    await page.keyboard.press(a!);
    await page.keyboard.press(b!);
    // Reduced motion: no fade, the matched tile stays with its label.
    await expect(tile("left", l)).toHaveAttribute("data-state", "matched");
    await expect(tile("left", l)).toBeVisible();
    await expect(tile("left", l)).toContainText("Correct");
  }
  await page.keyboard.press("Enter");
  await expect(feedback(page)).toBeVisible();
  await expect(feedback(page)).not.toContainText("Not quite");
  await page.keyboard.press("Enter");
  // It was the last item: no re-queue, straight to the summary.
  await page.waitForURL("**/lesson/sw.u01.l01/done");
});

test("quitting asks first, in the page", async ({ page }) => {
  await page.goto("/lesson/sw.u01.l01");
  await page.getByRole("button", { name: "Quit lesson", exact: true }).click();
  const dialog = page.getByRole("alertdialog", { name: "Quit this lesson?", exact: true });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await page.keyboard.press("Escape");
  await dialog.getByRole("button", { name: "Quit lesson", exact: true }).click();
  // Quit goes to /learn, which sends a learner without a course to onboarding.
  await page.waitForURL((url) => url.pathname === "/learn" || url.pathname === "/start");
});

test.describe("listen_type extras (M2-05)", () => {
  // Gĩkũyũ is pending since the owner's trust audit: a lead native reviewer approves this lesson
  // in the e2e database first (see approveLesson), so the ĩ/ũ checks still run.
  test.beforeAll(async ({ browser }, testInfo) => {
    await approveLesson(browser, testInfo, "ki", "ki.u01.l01");
  });

  test("types Wĩ with the helper key in a Gĩkũyũ listening item", async ({ page }) => {
    await page.goto("/lesson/ki.u01.l01");
    for (let i = 0; i < 9 && (await current(page)).type !== "listen_type"; i++) await answerByKeyboard(page, KI);
    const { id } = await current(page);
    expect(KI.get(id)?.answer.accepted).toContain("Wĩ mwega?");

    const input = page.getByLabel("Your answer", { exact: true });
    await expect(input).toBeFocused();
    await page.keyboard.type("W");
    await page.getByRole("button", { name: "Insert ĩ", exact: true }).click();
    await expect(input).toBeFocused();
    await page.keyboard.type(" mwega?");
    await expect(input).toHaveValue("Wĩ mwega?");
    expect(await input.evaluate((el: HTMLInputElement) => el.value === el.value.normalize("NFC") && el.value.includes("ĩ"))).toBe(true);

    await page.keyboard.press("Enter");
    await expect(feedback(page)).toContainText("Wega mũno!");
  });

  test("a missing tilde is accepted as almost, with the letter underlined", async ({ page }) => {
    await page.goto("/lesson/ki.u01.l01");
    for (let i = 0; i < 9 && (await current(page)).type !== "listen_type"; i++) await answerByKeyboard(page, KI);
    await page.keyboard.type("Wi mwega?");
    await page.keyboard.press("Enter");
    await expect(feedback(page)).toContainText("Almost: mind the tilde");
    await expect(feedback(page).locator('[data-diff="wrong"]')).toHaveText("ĩ");
  });

  test("Can't listen now removes listening items, for 15 minutes", async ({ page }) => {
    await page.goto("/lesson/sw.u01.l01");
    const progress = page.getByRole("progressbar", { name: "Lesson progress", exact: true });
    await expect(progress).toHaveAttribute("aria-valuemax", "9");
    await page.getByRole("button", { name: "Can't listen now", exact: true }).click();
    await expect(progress).toHaveAttribute("aria-valuemax", "7");
    await expect(page.getByRole("button", { name: "Can't listen now", exact: true })).toBeHidden();

    await page.reload();
    await expect(progress).toHaveAttribute("aria-valuemax", "7");
    for (let i = 0; i < 7; i++) expect(await answerByKeyboard(page, SW)).not.toBe("listen_type");
    await page.waitForURL("**/lesson/sw.u01.l01/done");
  });
});

test("Nandi items without recordings say audio is coming soon", async ({ page }) => {
  await page.goto("/lesson/kln-nandi.u01.l01");
  await expect(page.getByText("Audio coming soon", { exact: true })).toBeVisible();
  await expect(page.locator('[lang="kln"]').first()).toBeVisible();
});

for (const colorScheme of ["light", "dark"] as const) {
  test.describe(`axe (${colorScheme})`, () => {
    test.use({ colorScheme });

    // Gĩkũyũ is pending since the owner's trust audit: a lead native reviewer approves this lesson
    // in the e2e database first (see approveLesson), so the ĩ/ũ checks still run.
    test.beforeAll(async ({ browser }, testInfo) => {
      await approveLesson(browser, testInfo, "ki", "ki.u01.l01");
    });

    test("lesson page, while answering and with feedback, has 0 violations", async ({ page }) => {
      await page.goto("/lesson/sw.u01.l01");
      await expect(page.locator("html")).toHaveAttribute("data-theme", colorScheme);
      await current(page);
      await page.keyboard.press("1");
      await expectNoAxeViolations(page);
      await page.keyboard.press("Enter");
      await expect(feedback(page)).toBeVisible();
      await expectNoAxeViolations(page);
    });

    test("listening item with the key row has 0 violations", async ({ page }) => {
      await page.goto("/lesson/ki.u01.l01");
      for (let i = 0; i < 9 && (await current(page)).type !== "listen_type"; i++) await answerByKeyboard(page, KI);
      await expectNoAxeViolations(page);
    });

    test("lesson complete has 0 violations", async ({ page }) => {
      await page.addInitScript(() => {
        sessionStorage.setItem(
          "tamka.lessonResult.ki.u01.l01",
          JSON.stringify({
            lessonId: "ki.u01.l01",
            lang: "ki",
            title: "Saying hello",
            result: {
              xp: 24,
              accuracy: 0.92,
              duration_ms: 340000,
              new_words: [
                { lexeme: { id: "ki.ni_wega", text: "Nĩ wega", gloss_en: "thank you" }, next_review_at: new Date(Date.now() + 3 * 86400000).toISOString() },
                { lexeme: { id: "ki.wi_mwega", text: "Wĩ mwega?", gloss_en: "Are you well?" }, next_review_at: new Date(Date.now() + 86400000).toISOString() },
              ],
              streak: null,
            },
          }),
        );
      });
      await page.goto("/lesson/ki.u01.l01/done");
      await expect(page.getByRole("heading", { level: 1, name: "Wega mũno!", exact: true })).toBeVisible();
      await expectNoAxeViolations(page);
    });
  });
}
