/**
 * Lesson player e2e (M2-04, M2-05, M2-06) against the real API, database and loaded content.
 *
 * The test knows the right answers by reading the course JSON from content/ (the source of
 * truth), never by asking the API: the browser never sees answers before an attempt.
 *
 * Audio: CI has no object storage, so items carry `audio_status` but no `audio_url`. Listening
 * items are only served when their audio is "ready"; CI marks sw/ki listen_type items ready
 * (see .github/workflows/ci.yml) to stand in for the TTS batch. Nothing here plays audio.
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

interface ContentItem {
  id: string;
  type: string;
  answer: { options?: string[]; correct?: number; accepted?: string[]; pairs?: Array<[string, string]> };
}
interface Unit {
  lessons: Array<{ id: string; items: ContentItem[] }>;
}

const CONTENT = path.resolve(__dirname, "../../../content");
function itemsOf(file: string): Map<string, ContentItem> {
  const unit = JSON.parse(readFileSync(path.join(CONTENT, file), "utf8")) as Unit;
  return new Map(unit.lessons.flatMap((l) => l.items).map((i) => [i.id, i]));
}
const SW = itemsOf("sw/unit-01-greetings.json");
const KI = itemsOf("ki/unit-01-greetings.json");

const player = (page: Page) => page.locator("main[data-item-id]");
const feedback = (page: Page) => page.getByRole("status");

/** The current item's id and type, once the player shows one. */
async function current(page: Page): Promise<{ id: string; type: string }> {
  const main = player(page);
  await expect(main).toBeVisible();
  return { id: (await main.getAttribute("data-item-id"))!, type: (await main.getAttribute("data-item-type"))! };
}

/** The option texts in the order shown (the server shuffles them). */
async function optionTexts(page: Page): Promise<string[]> {
  const buttons = await page.getByRole("group", { name: "Answers", exact: true }).getByRole("button").all();
  return Promise.all(buttons.map(async (b) => (await b.locator("span").first().textContent()) ?? ""));
}

/** Answers the current item correctly with the keyboard only, then continues. */
async function answerByKeyboard(page: Page, items: Map<string, ContentItem>): Promise<string> {
  const { id, type } = await current(page);
  const item = items.get(id);
  if (!item) throw new Error(`${id} isn't in the content file`);
  const { answer } = item;

  if (type === "choose_meaning" || type === "choose_target") {
    const want = answer.options![answer.correct!]!;
    const texts = await optionTexts(page);
    const index = texts.indexOf(want);
    expect(index, `${want} among ${texts.join(" | ")}`).toBeGreaterThanOrEqual(0);
    await page.keyboard.press(String(index + 1));
  } else if (type === "listen_type") {
    await expect(page.getByLabel("Your answer", { exact: true })).toBeFocused();
    await page.keyboard.type(answer.accepted![0]!);
  } else if (type === "match_pairs") {
    const left = await page.locator('[data-side="left"] [data-text]').allTextContents();
    const right = await page.locator('[data-side="right"] [data-text]').allTextContents();
    for (const [l, r] of answer.pairs!) {
      const li = left.indexOf(l);
      const ri = right.indexOf(r);
      expect(li, `tile ${l}`).toBeGreaterThanOrEqual(0);
      expect(ri, `tile ${r}`).toBeGreaterThanOrEqual(0);
      // Left tiles are keys 1…n, right tiles n+1…2n. Keys match instantly; the server re-grades.
      await page.keyboard.press(String(li + 1));
      await page.keyboard.press(String(left.length + ri + 1));
    }
  } else {
    throw new Error(`unexpected item type ${type}`);
  }

  await expect(page.getByRole("button", { name: "Check", exact: true })).toBeEnabled();
  await page.keyboard.press("Enter");
  await expect(feedback(page)).toBeVisible();
  await expect(feedback(page)).not.toContainText("Not quite");
  await page.keyboard.press("Enter");
  // Wait for the sheet to go, so the next read sees the next item.
  await expect(page.locator(".tk-feedback")).toHaveCount(0);
  return type;
}

async function expectNoAxeViolations(page: Page) {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const results = await new AxeBuilder({ page }).analyze();
  expect(results.violations, JSON.stringify(results.violations.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target) })), null, 2)).toEqual([]);
}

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
  await page.waitForURL((url) => url.pathname === "/");
});

test.describe("listen_type extras (M2-05)", () => {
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
