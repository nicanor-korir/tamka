/**
 * PR screenshots (CLAUDE.md → How to work): full-page captures of the main screens at desktop and
 * phone width, light and dark, written to apps/web/screenshots/ and uploaded by CI as the
 * `screenshots` artifact. They document a change; they don't assert pixels.
 */
import path from "node:path";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { SW, completeLessonViaApi, enrolGuest, grantReviewer, recordableTask, signIn } from "./helpers";

const OUT = path.resolve(__dirname, "../screenshots");

const VIEWPORTS = [
  { name: "desktop", size: { width: 1440, height: 900 } },
  { name: "phone", size: { width: 390, height: 844 } },
] as const;

interface Shot {
  name: string;
  url: string;
  ready: (page: Page) => Promise<unknown>;
  guest?: boolean;
  /** After enrolling the guest, before the page loads (e.g. finish a lesson). */
  setup?: (page: Page) => Promise<void>;
}

const SHOTS: Shot[] = [
  { name: "landing", url: "/", ready: (p) => expect(p.getByRole("heading", { level: 1 })).toBeVisible() },
  { name: "start", url: "/start", ready: (p) => expect(p.getByRole("heading", { level: 1 })).toBeVisible() },
  // Not the sidebar: it's hidden below 768 px (the tab bar replaces it), so role queries skip it.
  // A brand-new learner ("Start here") and a returning one (lesson 1 done: streak, goal, reviews).
  { name: "learn", url: "/learn", guest: true, ready: (p) => expect(p.locator("main").first()).toBeVisible() },
  {
    name: "learn-returning",
    url: "/learn",
    guest: true,
    setup: (p) => completeLessonViaApi(p, "sw.u01.l01", SW),
    ready: (p) => expect(p.getByRole("link", { name: "Saying hello, completed", exact: true })).toBeVisible(),
  },
  { name: "lesson", url: "/lesson/sw.u01.l01", ready: (p) => expect(p.locator("main[data-item-id]")).toBeVisible() },
  { name: "review", url: "/review?lang=sw", guest: true, ready: (p) => expect(p.getByRole("heading", { level: 1 })).toBeVisible() },
  { name: "lexicon", url: "/lexicon", ready: (p) => expect(p.getByRole("heading", { level: 1, name: "Lexicon" })).toBeVisible() },
  { name: "word", url: "/lexicon/sw.asante", ready: (p) => expect(p.getByRole("heading", { level: 1, name: "Asante" })).toBeVisible() },
  { name: "quality", url: "/quality", ready: (p) => expect(p.getByRole("heading", { level: 1 })).toBeVisible() },
];

for (const colorScheme of ["light", "dark"] as const) {
  for (const viewport of VIEWPORTS) {
    test.describe(`screenshots (${viewport.name}, ${colorScheme})`, () => {
      test.use({ viewport: viewport.size, colorScheme });

      for (const shot of SHOTS) {
        test(shot.name, async ({ page }) => {
          await page.emulateMedia({ reducedMotion: "reduce" });
          if (shot.guest) await enrolGuest(page, "sw");
          if (shot.setup) await shot.setup(page);
          await page.goto(shot.url);
          await shot.ready(page);
          await page.screenshot({ path: path.join(OUT, `${shot.name}-${viewport.name}-${colorScheme}.png`), fullPage: true });
        });
      }
    });
  }
}

// Design pass: the landing's playable card after a wrong answer (the feedback sheet).
for (const colorScheme of ["light", "dark"] as const) {
  for (const viewport of VIEWPORTS) {
    test(`landing hero feedback (${viewport.name}, ${colorScheme})`, async ({ page }) => {
      await page.setViewportSize(viewport.size);
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      const demo = (await (await page.request.get("/api/v1/demo/item")).json()) as { item: { options: string[]; correct: number } };
      await page.goto("/");
      const sample = page.getByRole("region", { name: "Sample lesson", exact: true });
      const answers = sample.getByRole("group", { name: "Answers", exact: true }).getByRole("button");
      const wrong = demo.item.options.findIndex((_, i) => i !== demo.item.correct);
      await expect(async () => {
        await answers.nth(wrong).click();
        await expect(answers.nth(wrong)).toHaveAttribute("aria-pressed", "true", { timeout: 1_000 });
      }).toPass({ timeout: 20_000 });
      await sample.getByRole("button", { name: "Check", exact: true }).click();
      await expect(sample.getByRole("status")).toBeVisible();
      await sample.screenshot({ path: path.join(OUT, `landing-hero-feedback-${viewport.name}-${colorScheme}.png`) });
    });
  }
}

// M7-08: the reviewer recorder on a Gĩkũyũ item card and the voice consent dialog (both steps).
// One signed-in reviewer (sign-in links are rate limited); no consent is given, nothing recorded.
test.describe("screenshots: reviewer recorder and voice consent", () => {
  test.describe.configure({ mode: "serial" });
  let context: BrowserContext;

  test.beforeAll(async ({ browser }, testInfo) => {
    const email = `e2e-shots-voice-${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
    grantReviewer(email, "ki");
    context = await signIn(browser, email, testInfo);
  });
  test.afterAll(async () => {
    await context.close();
  });

  for (const colorScheme of ["light", "dark"] as const) {
    for (const viewport of VIEWPORTS) {
      test(`recorder and consent (${viewport.name}, ${colorScheme})`, async () => {
        const page = await context.newPage();
        await page.setViewportSize(viewport.size);
        await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        const detail = await recordableTask(page);
        await page.goto(`/reviewer?lang=ki&task=${detail.task.id}`);
        const recorder = page.locator(`article[data-task-id="${detail.task.id}"] [data-recorder]`);
        await expect(recorder.getByRole("heading", { name: "Record it in your voice" })).toBeVisible();
        await recorder.scrollIntoViewIfNeeded();
        const name = (part: string) => path.join(OUT, `reviewer-${part}-${viewport.name}-${colorScheme}.png`);
        await page.screenshot({ path: name("recorder") });
        await recorder.getByRole("button", { name: "Record", exact: true }).click();
        const intro = page.getByRole("dialog", { name: "Lend your voice to Gĩkũyũ" });
        await expect(intro).toBeVisible();
        await page.screenshot({ path: name("voice-consent-intro") });
        await intro.getByRole("button", { name: "Continue" }).click();
        const consent = page.getByRole("dialog", { name: "Before you record" });
        await consent.getByRole("checkbox", { name: /18 or over/ }).check();
        await consent.getByRole("checkbox", { name: /train its speech models/ }).check();
        await page.screenshot({ path: name("voice-consent") });
        await page.close();
      });
    }
  }
});

// P2: the "Needs audio" queue for a Nandi reviewer (counts, the queue, the word recorder).
// Nothing is recorded.
test.describe("screenshots: needs audio", () => {
  test.describe.configure({ mode: "serial" });
  let context: BrowserContext;

  test.beforeAll(async ({ browser }, testInfo) => {
    const email = `e2e-shots-audio-${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
    grantReviewer(email, "kln-nandi");
    context = await signIn(browser, email, testInfo);
  });
  test.afterAll(async () => {
    await context.close();
  });

  for (const colorScheme of ["light", "dark"] as const) {
    for (const viewport of VIEWPORTS) {
      test(`needs audio (${viewport.name}, ${colorScheme})`, async () => {
        const page = await context.newPage();
        await page.setViewportSize(viewport.size);
        await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await page.goto("/reviewer/audio?lang=kln-nandi");
        await expect(page.locator("[data-recorder]").getByRole("heading", { name: "Record it in your voice" })).toBeVisible();
        await page.screenshot({ path: path.join(OUT, `reviewer-needs-audio-${viewport.name}-${colorScheme}.png`), fullPage: true });
        await page.close();
      });
    }
  }
});
