/**
 * M3 learner journey e2e against the real API, database and loaded content:
 * landing → onboarding → first lesson (M3-01/02), progress on /learn that survives reloads, tabs
 * and cleared cookies (M3-03/04), saving progress by magic link to a second browser (M3-06), and
 * axe in light and dark on every M3 screen.
 *
 * Magic-link emails: the API runs with EMAIL_PROVIDER=console and EMAIL_OUTBOX_DIR=e2e/.outbox
 * (playwright.config.ts) and writes each email there as `{to, subject, text, html, link}`.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";
import { SW, answerByKeyboard, enrolGuest, expectNoAxeViolations, newestLink } from "./helpers";

/** Onboards a fresh guest into Kiswahili from /start and lands on the first lesson. */
async function onboardKiswahili(page: Page): Promise<void> {
  await page.goto("/start?lang=sw");
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page.getByRole("button", { name: /Family & heritage/ }).click();
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page.getByRole("button", { name: "Start first lesson", exact: true }).click();
  await page.waitForURL("**/lesson/sw.u01.l01");
}

/** Plays Kiswahili Unit 1 Lesson 1 to the end by keyboard and waits for the summary. */
async function finishFirstLesson(page: Page): Promise<void> {
  for (let i = 0; i < 9; i++) await answerByKeyboard(page, SW);
  await page.waitForURL("**/lesson/sw.u01.l01/done");
}

/** Lesson 1 done, lesson 2 current: what /learn shows after the first lesson. */
async function expectFirstLessonDone(page: Page): Promise<void> {
  await expect(page.getByRole("link", { name: "Saying hello, completed", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Names, yes and no, start lesson", exact: true })).toBeVisible();
}

test.describe("M3-01/02: landing to the first lesson", () => {
  test("takes at most 6 clicks", async ({ page }) => {
    let clicks = 0;
    const click = async (target: Locator) => {
      clicks++;
      await target.click();
    };

    await page.goto("/");
    await click(page.getByRole("banner").getByRole("link", { name: "Get started", exact: true }));
    await page.waitForURL("**/start");
    await click(page.getByRole("button", { name: /Kiswahili/ }));
    await click(page.getByRole("button", { name: "Continue", exact: true }));
    await click(page.getByRole("button", { name: /Family & heritage/ }));
    // The daily goal keeps its default (10 min) and the level its default (I'm new): no clicks.
    await expect(page.getByRole("button", { name: "10 min", exact: true })).toHaveAttribute("aria-pressed", "true");
    await click(page.getByRole("button", { name: "Continue", exact: true }));
    await expect(page.getByRole("button", { name: /I’m new/ })).toHaveAttribute("aria-pressed", "true");
    await click(page.getByRole("button", { name: "Start first lesson", exact: true }));

    await page.waitForURL("**/lesson/sw.u01.l01");
    await expect(page.locator("main[data-item-id]")).toBeVisible();
    expect(clicks).toBeLessThanOrEqual(6);
  });

  test("the whole first-lesson journey takes under 60 s (DoD M3, PRD journey 1)", async ({ page }, testInfo) => {
    // A script answers far faster than a person, so this bounds the app's own latency (page loads,
    // API round trips, grading, completion), not the human p50 the PRD tracks in analytics.
    const started = Date.now();
    await page.goto("/");
    await page.getByRole("banner").getByRole("link", { name: "Get started", exact: true }).click();
    // L-01: the landing has its own "Kiswahili" button now (the try-it slider), so wait for /start.
    await page.waitForURL("**/start");
    await page.getByRole("button", { name: /Kiswahili/ }).click();
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await page.getByRole("button", { name: /Family & heritage/ }).click();
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await page.getByRole("button", { name: "Start first lesson", exact: true }).click();
    await page.waitForURL("**/lesson/sw.u01.l01");
    const firstItemAt = Date.now();
    await finishFirstLesson(page);
    await expect(page.getByRole("heading", { level: 1, name: "Lesson complete", exact: true })).toBeVisible();
    const elapsed = Date.now() - started;
    testInfo.annotations.push(
      { type: "landing → first item (ms)", description: String(firstItemAt - started) },
      { type: "landing → lesson complete (ms)", description: String(elapsed) },
    );
    console.log(`journey timing: first item ${firstItemAt - started} ms, complete ${elapsed} ms`);
    expect(elapsed).toBeLessThan(60_000);
  });

  test("Continue waits for a choice on each step", async ({ page }) => {
    await page.goto("/start");
    const next = page.getByRole("button", { name: "Continue", exact: true });
    await expect(next).toBeDisabled();
    await expect(page.getByRole("button", { name: /Sheng/ })).toHaveCount(0);
    await page.getByRole("button", { name: /Nandi/ }).click();
    await next.click();
    await expect(page.getByRole("heading", { level: 1, name: "Why are you learning Nandi?" })).toBeFocused();
    await expect(next).toBeDisabled();
    await page.getByRole("button", { name: "Back", exact: true }).click();
    await expect(page.getByRole("button", { name: /Nandi/ })).toHaveAttribute("aria-pressed", "true");
  });
});

test.describe("landing without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  test("renders its content and links", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1, name: "Speak Kenya's languages the way people really talk." })).toBeVisible();
    // The hero card is the API's demo item (a verified choose_meaning item), server-rendered: its
    // text, its options and a link to the whole lesson work without JavaScript (design pass item 1).
    // L-01: the first slide (Kiswahili) is the one shown; the others stay hidden without JS.
    const demo = (await (await page.request.get("/api/v1/demo/item?lang=sw")).json()) as { item: { text: string; options: string[] }; lesson: { id: string; lang: string } };
    const sample = page.getByRole("region", { name: "Sample lesson", exact: true });
    await expect(sample.locator("p", { hasText: demo.item.text }).first()).toBeVisible();
    await expect(sample.getByRole("group", { name: "Answers", exact: true }).getByRole("button")).toHaveCount(demo.item.options.length);
    await expect(sample.getByRole("link", { name: /^Try the whole lesson/ })).toHaveAttribute("href", `/lesson/${demo.lesson.id}`);
    await expect(page.getByRole("banner").getByRole("link", { name: "Get started", exact: true })).toHaveAttribute("href", "/start");
    await expect(page.getByRole("banner").getByRole("link", { name: "Log in", exact: true })).toHaveAttribute("href", "/save?intent=login");
    for (const heading of ["Hear it. Say it. Keep it.", "Two to learn now, three on the way", "AI you can check.", "Speak Gĩkũyũ, Nandi or Sheng? Help check the course."]) {
      await expect(page.getByRole("heading", { level: 2, name: heading })).toBeVisible();
    }
    const languages = page.locator("#languages li");
    await expect(languages).toHaveCount(5);
    await expect(page.locator('#languages a[href="/start?lang=sw"]')).toBeVisible();
    await expect(page.locator('#languages a[href="/start?lang=kln-nandi"]')).toContainText("Chamgei! Iamunee?");
    // Gĩkũyũ is coming soon until native reviewers check it (owner decision 2026-11-23); its card recruits them.
    await expect(page.locator("#languages").getByText("Coming soon", { exact: true })).toHaveCount(3);
    await expect(page.locator('#languages a[href="/start?lang=ki"]')).toHaveCount(0);
    await expect(page.locator("#languages").getByRole("link", { name: "Speak Gĩkũyũ? Help us build it", exact: true })).toHaveAttribute("href", "/reviewers/join?lang=ki");
    await expect(page.getByRole("contentinfo").getByText("See you tomorrow.", { exact: false })).toBeVisible();

    // In-page navigation works without JS.
    await page.getByRole("navigation", { name: "Main", exact: true }).getByRole("link", { name: "How the AI is checked", exact: true }).click();
    await expect(page).toHaveURL(/#trust$/);
  });
});

test.describe("M3-03/04: progress on /learn", () => {
  test("survives a reload and a new tab; clearing cookies starts fresh", async ({ page, context }) => {
    await onboardKiswahili(page);
    await finishFirstLesson(page);
    await expect(page.getByRole("heading", { name: "Save your progress", exact: true })).toBeVisible();
    await page.getByRole("link", { name: "Continue", exact: true }).click();
    await page.waitForURL((url) => url.pathname === "/learn");
    await expectFirstLessonDone(page);
    await expect(page.getByText("Lesson 2 · 5 min", { exact: true })).toBeVisible();
    // The completion reached the stats too: this week's XP counts the lesson.
    const xp = await page.locator(".tk-stat.xp").first().textContent();
    expect(Number(/(\d+)\s*XP/.exec(xp ?? "")?.[1] ?? 0), `XP stat "${xp}"`).toBeGreaterThan(0);

    await page.reload();
    await expectFirstLessonDone(page);

    const tab = await context.newPage();
    await tab.goto("/learn");
    await expectFirstLessonDone(tab);

    await context.clearCookies();
    await tab.goto("/learn");
    await tab.waitForURL((url) => url.pathname === "/start");
    await expect(tab.getByRole("heading", { level: 1, name: "Which language do you want to speak?" })).toBeVisible();
  });

  test("the next unit is a locked preview, and the Guidebook link opens the unit guidebook", async ({ page }) => {
    await enrolGuest(page, "sw");
    await page.goto("/learn");
    const next = page.locator('section[data-state="locked"]');
    await expect(next.getByRole("heading", { level: 2, name: "At the market" })).toBeVisible();
    await expect(next).toContainText("Locked.");
    // Design pass item 6: the locked unit shows its lessons too (locked), so the page isn't empty.
    const servable = (await (await page.request.get("/api/v1/courses/sw/path")).json()) as { units: Array<{ id: string; lessons: unknown[] }> };
    await expect(next.locator(".tk-node.is-locked")).toHaveCount(servable.units.find((u) => u.id === "sw.u02")?.lessons.length ?? 0);
    await page.getByRole("link", { name: "Guidebook: Greetings", exact: true }).click();
    await page.waitForURL("**/learn/unit/sw.u01/guide");
    await expect(page.getByRole("heading", { level: 1, name: "Greetings" })).toBeVisible();
    await expect(page.getByRole("cell", { name: "Kwaheri", exact: true })).toBeVisible();
    await expect(page.getByRole("link", { name: "Start lesson: Saying hello", exact: true })).toBeVisible();
    await expectNoAxeViolations(page);
  });

  test("without a session, /learn goes to onboarding", async ({ page }) => {
    await page.goto("/learn");
    await page.waitForURL((url) => url.pathname === "/start");
  });

  test("a locked lesson explains why, by keyboard", async ({ page }) => {
    await enrolGuest(page, "sw");
    await page.goto("/learn");
    const locked = page.getByRole("button", { name: "Names, yes and no, locked", exact: true });
    await locked.focus();
    await page.keyboard.press("Enter");
    await expect(locked).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByText("Finish “Saying hello” to unlock this lesson.", { exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(locked).toHaveAttribute("aria-expanded", "false");
    await expect(locked).toBeFocused();
    await expect(page.getByText("Finish “Saying hello” to unlock this lesson.", { exact: true })).toHaveCount(0);
  });
});

test.describe("M3-06: save progress", () => {
  test("a guest saves by email and finds the same progress in a second browser", async ({ page, browser }, testInfo) => {
    await onboardKiswahili(page);
    await finishFirstLesson(page);
    await page.getByRole("link", { name: "Save progress", exact: true }).click();
    await page.waitForURL("**/save");

    const email = `e2e-${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
    await page.getByLabel("Email", { exact: true }).fill(email);
    await page.getByRole("button", { name: "Send me a link", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Check your email" })).toBeVisible();

    await expect.poll(() => newestLink(email), { timeout: 10_000 }).not.toBeNull();
    const link = newestLink(email)!;
    expect(new URL(link).pathname).toBe("/auth/callback");

    const second = await browser.newContext({ baseURL: testInfo.project.use.baseURL });
    try {
      const other = await second.newPage();
      await other.goto(link);
      await other.waitForURL((url) => url.pathname === "/learn");
      await expectFirstLessonDone(other);
      // Users aren't asked to save again.
      await expect(other.getByRole("link", { name: "Save progress", exact: true })).toHaveCount(0);

      const me = await other.request.get("/api/v1/me");
      expect(me.ok()).toBe(true);
      const body = (await me.json()) as { kind: string; email?: string };
      expect(body.kind).toBe("user");
      expect(body.email?.toLowerCase()).toBe(email.toLowerCase());

      // The link is single-use.
      await other.goto(link);
      await expect(other.getByRole("heading", { level: 1, name: "This link has expired" })).toBeVisible();
    } finally {
      await second.close();
    }
  });
});

test.describe("Gĩkũyũ is coming soon (owner decision 2026-11-23)", () => {
  test("it can't be picked on /start; its card leads to the reviewer sign-up, which saves the form", async ({ page }, testInfo) => {
    await page.goto("/start?lang=ki");
    await expect(page.getByRole("button", { name: /Gĩkũyũ/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Continue", exact: true })).toBeDisabled();
    await page.getByRole("link", { name: "Speak Gĩkũyũ? Help us build it", exact: true }).click();
    await page.waitForURL("**/reviewers/join?lang=ki");
    await expect(page.getByRole("heading", { level: 1, name: "Help us build Gĩkũyũ" })).toBeVisible();
    await expect(page.getByLabel("Language", { exact: true })).toHaveValue("ki");
    await expectNoAxeViolations(page);

    // How well they speak it, then consent, are required.
    await page.getByLabel("Email", { exact: true }).fill(`reviewer-${Date.now()}-${testInfo.workerIndex}@example.com`);
    await page.getByRole("button", { name: "Send", exact: true }).click();
    await expect(page.getByText("Choose how well you speak Gĩkũyũ.", { exact: true })).toBeVisible();
    await page.getByLabel("Native speaker", { exact: true }).check();
    await page.getByRole("button", { name: "Send", exact: true }).click();
    await expect(page.getByText("Tick the box so we may email you about reviewing.", { exact: true })).toBeVisible();

    await page.getByLabel(/Dialect or area/).fill("Nyeri");
    await page.getByLabel("Tamka may email me about reviewing Gĩkũyũ.", { exact: true }).check();
    await page.getByRole("button", { name: "Send", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Thank you!" })).toBeVisible();
    await expect(page.getByRole("status")).toHaveText("We'll email you about reviewing Gĩkũyũ.");
    await expectNoAxeViolations(page);
  });

  test("the API refuses to enrol in it", async ({ page }) => {
    await page.request.post("/api/v1/session/guest");
    const csrf = (await page.context().cookies()).find((c) => c.name === "tamka_csrf")?.value ?? "";
    const res = await page.request.post("/api/v1/enrolments", {
      headers: { "X-CSRF-Token": csrf },
      data: { lang: "ki", goal: "family", daily_min: 10, level: "new", timezone: "Africa/Nairobi" },
    });
    expect(res.status()).toBe(400);
    expect(((await res.json()) as { error: { code: string } }).error.code).toBe("language_not_available");
  });
});

for (const colorScheme of ["light", "dark"] as const) {
  test.describe(`axe on M3 screens (${colorScheme})`, () => {
    test.use({ colorScheme });

    test("landing", async ({ page }) => {
      await page.goto("/");
      await expect(page.locator("html")).toHaveAttribute("data-theme", colorScheme);
      await expectNoAxeViolations(page);
    });

    test("onboarding, every step", async ({ page }) => {
      await page.goto("/start");
      await expectNoAxeViolations(page);
      await page.getByRole("button", { name: /Kiswahili/ }).click();
      await expectNoAxeViolations(page);
      await page.getByRole("button", { name: "Continue", exact: true }).click();
      await page.getByRole("button", { name: /Music & culture/ }).click();
      await expectNoAxeViolations(page);
      await page.getByRole("button", { name: "Continue", exact: true }).click();
      await expect(page.getByRole("heading", { level: 1, name: "How much Kiswahili do you know?" })).toBeVisible();
      await expectNoAxeViolations(page);
    });

    for (const viewport of [
      { name: "desktop", size: { width: 1280, height: 800 } },
      { name: "390px phone", size: { width: 390, height: 844 } },
    ]) {
      test(`learn (${viewport.name})`, async ({ page }) => {
        await page.setViewportSize(viewport.size);
        await enrolGuest(page, "sw");
        await page.goto("/learn");
        await expect(page.getByRole("link", { name: "Saying hello, start lesson", exact: true })).toBeVisible();
        await expect(page.getByRole("navigation", { name: viewport.name === "desktop" ? "App" : "Tabs" })).toBeVisible();
        await expectNoAxeViolations(page);
        // With the language menu open and a lock explanation showing (keyboard, so nothing overlaps a tap).
        await page.locator("summary.tk-lang").click();
        await page.getByRole("button", { name: "Names, yes and no, locked", exact: true }).focus();
        await page.keyboard.press("Enter");
        await expect(page.getByText("Finish “Saying hello” to unlock this lesson.", { exact: true })).toBeVisible();
        await expectNoAxeViolations(page);
      });
    }

    test("save progress", async ({ page }) => {
      await page.goto("/save");
      await expect(page.getByRole("heading", { level: 1, name: "Save your progress" })).toBeVisible();
      await expectNoAxeViolations(page);
    });
  });
}
