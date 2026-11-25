/**
 * M7-01 keyboard journeys: the main flows with Tab, Shift+Tab, Space, Enter, arrows and Escape only
 * (no mouse and no number shortcuts), against the real API and loaded content. At every stop the
 * focused control shows a visible focus indicator with at least 3:1 contrast (helpers.ts →
 * focusStop), dialogs close on Escape and give focus back to their opener, and the lesson's verdict
 * reaches exactly one live region, once per answer.
 *
 * - onboarding → Kiswahili lesson 1 (choose_meaning, choose_target, listen_type, match_pairs) → done → /learn
 * - Speak on a lesson item (record, stop, play the take and the native clip)
 * - a review session with words due
 * - settings: theme, daily goal, strict tildes; and the delete dialog (signed in)
 * - reviewer word review: open and cancel the reason picker and the correction, then skip a word
 */
import { expect, test, type Locator, type Page } from "@playwright/test";
import {
  SPEAK_ITEM,
  SPEAK_LESSON,
  SW,
  ageCards,
  completeLessonViaApi,
  current,
  enrolGuest,
  expectFocusVisible,
  grantReviewer,
  isFocused,
  itemsOf,
  recordNativeClip,
  signIn,
  tabTo,
  type ContentItem,
} from "./helpers";

const DESKTOP = { width: 1440, height: 900 };
/** Review items can come from any Kiswahili unit that practises a due word. */
const SW_ALL = new Map([...SW, ...itemsOf("sw/unit-02-market.json")]);

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const exactly = (s: string) => new RegExp(`^\\s*${escape(s)}\\s*$`);

test.beforeEach(async ({ page }) => {
  await page.setViewportSize(DESKTOP);
  await page.emulateMedia({ reducedMotion: "reduce" });
});

/** Presses `key` on the focused control once the page has hydrated (a click handler is attached). */
async function pressUntil(page: Page, key: string, done: () => Promise<unknown>, focus: Locator): Promise<void> {
  await expect(async () => {
    if (!(await isFocused(focus))) await focus.focus();
    await page.keyboard.press(key);
    await done();
  }).toPass({ timeout: 20_000 });
}

/** Counts feedback sheets mounted from now on (each mount is an announcement). */
async function watchFeedback(page: Page): Promise<void> {
  await page.evaluate(() => {
    const w = window as unknown as { __sheets: number; __sheetObserver?: MutationObserver };
    w.__sheetObserver?.disconnect();
    w.__sheets = 0;
    w.__sheetObserver = new MutationObserver((records) => {
      for (const r of records)
        for (const n of Array.from(r.addedNodes)) if (n instanceof Element && (n.matches(".tk-feedback") || n.querySelector(".tk-feedback"))) w.__sheets++;
    });
    w.__sheetObserver.observe(document.body, { subtree: true, childList: true });
  });
}

/**
 * After Check: focus is on the sheet's first button (visible), the verdict's title is in exactly one
 * live region, no live region sits inside another (a nested one is read twice), and the sheet was
 * mounted once.
 */
async function expectFeedbackAnnouncedOnce(page: Page): Promise<void> {
  const sheet = page.locator(".tk-feedback");
  await expect(sheet).toHaveCount(1);
  await expect.poll(() => page.evaluate(() => !!document.activeElement?.closest(".tk-feedback"))).toBe(true);
  await expectFocusVisible(page);
  await page.waitForTimeout(250);
  const live = await page.evaluate(() => {
    const LIVE = '[aria-live]:not([aria-live="off"]), [role="status"], [role="alert"], [role="log"]';
    const regions = Array.from(document.querySelectorAll(LIVE));
    const title = document.querySelector(".tk-feedback .tk-feedback-title")?.textContent?.trim() ?? "";
    return {
      title,
      nested: regions.filter((r) => r.parentElement?.closest(LIVE)).map((r) => r.outerHTML.slice(0, 120)),
      withTitle: regions.filter((r) => title && (r.textContent ?? "").includes(title)).length,
      mounts: (window as unknown as { __sheets: number }).__sheets,
    };
  });
  expect(live.title).not.toBe("");
  expect(live.nested, "live regions inside live regions").toEqual([]);
  expect(live.withTitle, `live regions announcing “${live.title}”`).toBe(1);
  expect(live.mounts, "feedback sheet mounts").toBe(1);
}

/** Answers the current item correctly with Tab, Space and typing only, then continues with Space. */
async function answerByTab(page: Page, items: Map<string, ContentItem>): Promise<string> {
  const { id, type } = await current(page);
  const item = items.get(id);
  if (!item) throw new Error(`${id} isn't in the content file`);
  const { answer } = item;
  const check = page.getByRole("button", { name: "Check", exact: true });

  if (type === "choose_meaning" || type === "choose_target") {
    const want = answer.options![answer.correct!]!;
    const option = page
      .getByRole("group", { name: "Answers", exact: true })
      .getByRole("button")
      .filter({ has: page.locator("span", { hasText: exactly(want) }) });
    await tabTo(page, option);
    await page.keyboard.press("Space");
    await expect(check).toBeEnabled();
    await tabTo(page, check);
  } else if (type === "listen_type") {
    const field = page.getByLabel("Your answer", { exact: true });
    await expect(field).toBeFocused();
    await expectFocusVisible(page);
    await page.keyboard.type(answer.accepted![0]!);
    await tabTo(page, check);
  } else if (type === "match_pairs") {
    const tile = (side: string, text: string) => page.locator(`button[data-side="${side}"]`).filter({ has: page.locator("[data-text]", { hasText: exactly(text) }) });
    for (const [l, r] of answer.pairs!) {
      await tabTo(page, tile("left", l));
      await page.keyboard.press("Space");
      await expect(tile("left", l)).toHaveAttribute("aria-pressed", "true");
      await tabTo(page, tile("right", r));
      await page.keyboard.press("Space");
      await expect(tile("left", l)).toHaveAttribute("data-state", "matched");
      // The matched tiles are disabled: focus moves on instead of dropping to <body>.
      await expectFocusVisible(page);
    }
    // Every pair matched: focus is on Check.
    await expect(check).toBeFocused();
  } else {
    throw new Error(`unexpected item type ${type}`);
  }

  await watchFeedback(page);
  await page.keyboard.press("Space");
  await expectFeedbackAnnouncedOnce(page);
  await expect(page.locator(".tk-feedback")).not.toContainText("Not quite");
  await page.keyboard.press("Space");
  await expect(page.locator(".tk-feedback")).toHaveCount(0);
  return type;
}

test("onboarding → lesson (every item type) → done → /learn, keyboard only", async ({ page }) => {
  test.setTimeout(240_000);
  await page.goto("/start");

  // Step 1: the language. Space on a card picks it; Continue moves focus to the next step's heading.
  const kiswahili = page.getByRole("group", { name: "Languages" }).getByRole("button", { name: /Kiswahili/ });
  await tabTo(page, kiswahili);
  await pressUntil(page, "Space", () => expect(kiswahili).toHaveAttribute("aria-pressed", "true", { timeout: 1_000 }), kiswahili);
  const next = page.getByRole("button", { name: "Continue", exact: true });
  await tabTo(page, next);
  await page.keyboard.press("Space");
  await expect(page.getByRole("heading", { level: 1, name: "Why are you learning Kiswahili?" })).toBeFocused();

  // Step 2: the goal (the daily goal keeps its default).
  const family = page.getByRole("button", { name: /Family & heritage/ });
  await tabTo(page, family);
  await page.keyboard.press("Space");
  await expect(family).toHaveAttribute("aria-pressed", "true");
  await tabTo(page, next);
  await page.keyboard.press("Space");
  await expect(page.getByRole("heading", { level: 1, name: "How much Kiswahili do you know?" })).toBeFocused();

  // Step 3: the level keeps "I'm new"; Start first lesson.
  const start = page.getByRole("button", { name: "Start first lesson", exact: true });
  await tabTo(page, start);
  await page.keyboard.press("Space");
  await page.waitForURL("**/lesson/sw.u01.l01");
  await expect(page.locator("main[data-item-id]")).toBeVisible();

  // The quit dialog: focus starts inside it, Tab stays inside, Escape closes it and focus returns to Quit.
  const quit = page.getByRole("button", { name: "Quit lesson", exact: true });
  await tabTo(page, quit, { back: true });
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("alertdialog", { name: "Quit this lesson?", exact: true });
  await expect(dialog).toBeVisible();
  for (let i = 0; i < 4; i++) {
    expect(await page.evaluate(() => !!document.activeElement?.closest('[role="alertdialog"]')), "focus stays in the dialog").toBe(true);
    await expectFocusVisible(page);
    await page.keyboard.press("Tab");
  }
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(quit).toBeFocused();

  const types = new Set<string>();
  for (let i = 0; i < 9; i++) types.add(await answerByTab(page, SW));
  expect([...types].sort()).toEqual(["choose_meaning", "choose_target", "listen_type", "match_pairs"]);

  await page.waitForURL("**/lesson/sw.u01.l01/done");
  await expect(page.getByRole("heading", { level: 1, name: "Lesson complete", exact: true })).toBeVisible();
  const cont = page.getByRole("link", { name: "Continue", exact: true });
  await tabTo(page, cont, { max: 60 });
  await page.keyboard.press("Enter");
  await page.waitForURL((url) => url.pathname === "/learn");
  await expect(page.getByRole("link", { name: "Saying hello, completed", exact: true })).toBeVisible();
});

test.describe("Speak by keyboard", () => {
  test.beforeAll(async ({ browser }, testInfo) => {
    await recordNativeClip(browser, testInfo);
  });

  test("record, stop, play the take and the native clip; focus visible throughout", async ({ page }) => {
    test.setTimeout(180_000);
    await page.context().grantPermissions(["microphone"]);
    await enrolGuest(page, "sw");
    await page.goto(`/lesson/${SPEAK_LESSON}`);
    await expect(page.locator("main[data-item-id]")).toBeVisible();
    for (let i = 0; i < 8 && (await current(page)).id !== SPEAK_ITEM; i++) await answerByTab(page, SW);
    expect((await current(page)).id).toBe(SPEAK_ITEM);

    await tabTo(page, page.getByRole("button", { name: "Speak", exact: true }));
    await page.keyboard.press("Enter");
    const panel = page.locator("[data-speak]");
    const record = panel.getByRole("button", { name: "Record", exact: true });
    await expect(record).toBeFocused();
    await expectFocusVisible(page);
    await page.keyboard.press("Enter");
    await page.waitForTimeout(1_500);
    await expect(panel.getByRole("button", { name: "Stop", exact: true })).toBeFocused();
    await expectFocusVisible(page);
    await page.keyboard.press("Enter");
    await expect(panel).toHaveAttribute("data-phase", "recorded");
    await expect(panel.getByRole("button", { name: "Play your take", exact: true })).toBeFocused();
    await expectFocusVisible(page);
    await tabTo(page, panel.getByRole("button", { name: "Play the native clip", exact: true }));
    await page.keyboard.press("Enter");
    await expect(panel.getByRole("alert")).toHaveCount(0);

    // And the item can still be answered by keyboard.
    await answerByTab(page, SW);
  });
});

test("a review session with words due, keyboard only", async ({ page }) => {
  test.setTimeout(240_000);
  await enrolGuest(page, "sw");
  await completeLessonViaApi(page, "sw.u01.l01", SW);
  const me = (await (await page.request.get("/api/v1/me")).json()) as { id: string };
  ageCards(me.id, 30);

  await page.goto("/review?lang=sw");
  const start = page.getByRole("link", { name: /^Start review/ });
  await tabTo(page, start, { max: 60 });
  await page.keyboard.press("Enter");
  await page.waitForURL((url) => url.pathname === "/review/session");
  await expect(page.locator("main[data-item-id]")).toBeVisible();
  for (let i = 0; i < 40 && (await page.locator("main[data-item-id]").count()) > 0; i++) await answerByTab(page, SW_ALL);

  const done = page.getByRole("heading", { level: 1, name: "Review done", exact: true });
  await expect(done).toBeFocused();
  await tabTo(page, page.getByRole("link", { name: "Continue", exact: true }));
  await page.keyboard.press("Enter");
  await page.waitForURL((url) => url.pathname === "/review");
});

test("settings: theme, daily goal and strict tildes, keyboard only", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  await enrolGuest(page, "sw");
  await page.goto("/settings");
  await expect(page.getByRole("heading", { level: 1, name: "Profile and settings" })).toBeVisible();
  const status = page.locator("[data-settings-status]");

  // A radio group is one Tab stop (its checked radio); arrows change the choice.
  const theme = page.getByRole("radiogroup", { name: "Theme" });
  await tabTo(page, theme.getByRole("radio", { checked: true }), { max: 80 });
  for (let i = 0; i < 3 && !(await theme.getByRole("radio", { name: "Dark" }).isChecked()); i++) {
    await page.keyboard.press("ArrowRight");
    await expectFocusVisible(page);
  }
  await expect(status).toHaveText("Theme: dark. Saved.");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  // Still visible, now against the dark surfaces.
  await expectFocusVisible(page);

  const goal = page.getByRole("radiogroup", { name: "Kiswahili Daily goal", exact: true });
  await tabTo(page, goal.getByRole("radio", { name: "10 min", exact: true }), { max: 80 });
  await page.keyboard.press("ArrowRight");
  await expect(goal.getByRole("radio", { name: "15 min", exact: true })).toBeChecked();
  await expect(goal.getByRole("radio", { name: "15 min", exact: true })).toBeFocused();
  await expect(status).toHaveText("Kiswahili daily goal: 15 minutes. Saved.");

  const strict = page.getByRole("switch", { name: /Strict tildes/ });
  await tabTo(page, strict, { max: 80 });
  await page.keyboard.press("Space");
  await expect(strict).toBeChecked();
  await expect(status).toHaveText("Strict tildes on. Saved.");
  await expectFocusVisible(page);
});

test("settings: the delete dialog by keyboard (Escape keeps the account, focus back on Delete…)", async ({ browser }, testInfo) => {
  const context = await signIn(browser, `e2e-a11y-kb-delete-${Date.now()}-${testInfo.retry}@example.com`, testInfo);
  try {
    const page = await context.newPage();
    await page.setViewportSize(DESKTOP);
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/settings");
    const open = page.getByRole("button", { name: "Delete…" });
    await tabTo(page, open, { max: 80 });
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("alertdialog", { name: "Delete your account?" });
    await expect(dialog.getByRole("button", { name: "Keep my account" })).toBeFocused();
    for (let i = 0; i < 5; i++) {
      expect(await page.evaluate(() => !!document.activeElement?.closest('[role="alertdialog"]')), "focus stays in the dialog").toBe(true);
      await expectFocusVisible(page);
      await page.keyboard.press("Tab");
    }
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(open).toBeFocused();
    await expectFocusVisible(page);
    expect(((await (await page.request.get("/api/v1/me")).json()) as { kind: string }).kind).toBe("user");
  } finally {
    await context.close();
  }
});

test("reviewer word review by keyboard: Escape returns focus to Reject and Correct; skip moves on", async ({ browser }, testInfo) => {
  test.setTimeout(120_000);
  const email = `e2e-a11y-kb-words-${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
  grantReviewer(email, "sw");
  const context = await signIn(browser, email, testInfo);
  try {
    const page = await context.newPage();
    await page.setViewportSize(DESKTOP);
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/reviewer/words?lang=sw&source=ai-candidate");
    const card = page.locator("article[data-lexeme-id]");
    await expect(card).toBeVisible();

    // The reason picker: opened from Reject, Escape closes it and focus is back on Reject.
    const reject = card.getByRole("button", { name: /^Reject/ });
    await tabTo(page, reject, { max: 80 });
    await pressUntil(page, "Enter", () => expect(page.getByRole("group", { name: "Why reject it? Press 1 to 4" })).toBeVisible({ timeout: 1_000 }), reject);
    await expectFocusVisible(page);
    await page.keyboard.press("Escape");
    await expect(page.getByRole("group", { name: "Why reject it? Press 1 to 4" })).toBeHidden();
    await expect(card.getByRole("button", { name: /^Reject/ })).toBeFocused();

    // The correction form: opened from Correct, focus in the word field, Escape back to Correct.
    const correct = card.getByRole("button", { name: /^Correct/ });
    await tabTo(page, correct, { back: true });
    await page.keyboard.press("Enter");
    await expect(page.getByLabel("Word or phrase", { exact: true })).toBeFocused();
    await expectFocusVisible(page);
    await page.keyboard.press("Escape");
    await expect(card.getByRole("button", { name: /^Correct/ })).toBeFocused();

    // Decide with Tab and Enter: the next word's heading takes focus and the result is announced.
    // (Skip, not approve: word-review.spec.ts counts approvals on these words.)
    const id = await card.getAttribute("data-lexeme-id");
    const skip = card.getByRole("button", { name: /^Not sure, skip/ });
    await tabTo(page, skip);
    await expectFocusVisible(page);
    await page.keyboard.press("Enter");
    await expect(page.locator("[data-word-status]")).toHaveText(/^Skipped “.+”\. Another reviewer will see it\.$/);
    await expect(page.getByRole("heading", { level: 2, name: /^Kiswahili word, / })).toBeFocused();
    await expect(card).not.toHaveAttribute("data-lexeme-id", id!);
  } finally {
    await context.close();
  }
});
