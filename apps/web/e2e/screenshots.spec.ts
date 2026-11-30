/**
 * PR screenshots (CLAUDE.md → How to work): full-page captures of the main screens at desktop and
 * phone width, light and dark, written to apps/web/screenshots/ and uploaded by CI as the
 * `screenshots` artifact. They document a change; they don't assert pixels.
 */
import path from "node:path";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { SW, completeLessonViaApi, enrolGuest, grantAdmin, grantReviewer, recordableTask, signIn } from "./helpers";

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
  // M8-02: a brand-new learner, and one with two lessons done today (a few wrong answers first,
  // 10 minutes in all: today's goal is met), so the tiles, skills, week and words have real data.
  { name: "progress", url: "/progress?lang=sw", guest: true, ready: (p) => expect(p.getByRole("heading", { level: 1, name: "Your progress" })).toBeVisible() },
  {
    name: "progress-returning",
    url: "/progress?lang=sw",
    guest: true,
    setup: async (p) => {
      await completeLessonViaApi(p, "sw.u01.l01", SW, { wrongFirst: 3, durationMs: 360_000 });
      await completeLessonViaApi(p, "sw.u01.l02", SW, { wrongFirst: 1 });
    },
    ready: (p) => expect(p.getByRole("table", { name: /Your Kiswahili words/ })).toBeVisible(),
  },
  { name: "lexicon", url: "/lexicon", ready: (p) => expect(p.getByRole("heading", { level: 1, name: "Lexicon" })).toBeVisible() },
  { name: "word", url: "/lexicon/sw.asante", ready: (p) => expect(p.getByRole("heading", { level: 1, name: "Asante" })).toBeVisible() },
  { name: "quality", url: "/quality", ready: (p) => expect(p.getByRole("heading", { level: 1 })).toBeVisible() },
  // C-01: the privacy notice and terms (drafts).
  { name: "privacy", url: "/privacy", ready: (p) => expect(p.getByRole("heading", { level: 1, name: "Privacy notice" })).toBeVisible() },
  { name: "terms", url: "/terms", ready: (p) => expect(p.getByRole("heading", { level: 1, name: "Terms of use" })).toBeVisible() },
  // M8-03: a guest's Profile and settings (the signed-in page: settings-user-*, in settings.spec.ts).
  {
    name: "settings",
    url: "/settings",
    guest: true,
    ready: (p) => expect(p.getByRole("heading", { level: 1, name: "Profile and settings" })).toBeVisible(),
  },
  // P7: the sign-up form (level, dialect or area, "I can record audio").
  { name: "reviewers-join", url: "/reviewers/join?lang=kln-nandi", ready: (p) => expect(p.getByRole("heading", { level: 1, name: "Help us build Nandi" })).toBeVisible() },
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
      const demo = (await (await page.request.get("/api/v1/demo/item?lang=sw")).json()) as { item: { options: string[]; correct: number } };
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

// L-01: each slide of the landing's try-it slider (Kiswahili, Nandi), picked with its language button.
for (const colorScheme of ["light", "dark"] as const) {
  for (const viewport of VIEWPORTS) {
    test(`landing hero slides (${viewport.name}, ${colorScheme})`, async ({ page }) => {
      await page.setViewportSize(viewport.size);
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await page.goto("/");
      const carousel = page.getByRole("region", { name: "Try a sample question", exact: true });
      const picker = carousel.getByRole("group", { name: "Sample language", exact: true });
      for (const [name, code] of [["Kiswahili", "sw"], ["Nandi", "kln-nandi"]] as const) {
        await expect(async () => {
          await picker.getByRole("button", { name, exact: true }).click();
          await expect(page.locator('[aria-roledescription="slide"]:not([aria-hidden])')).toHaveAttribute("data-lang", code, { timeout: 1_000 });
        }).toPass({ timeout: 20_000 });
        await carousel.screenshot({ path: path.join(OUT, `landing-hero-slide-${code}-${viewport.name}-${colorScheme}.png`) });
      }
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

// P7: a Kiswahili lead's applications page (two sign-ups: a native speaker who can record and a
// fluent one with no details), and the welcome a newly invited reviewer sees on /reviewer.
test.describe("screenshots: reviewer applications", () => {
  test.describe.configure({ mode: "serial" });
  let context: BrowserContext;

  test.beforeAll(async ({ browser }, testInfo) => {
    const run = `${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}`;
    const guest = await browser.newContext({ baseURL: testInfo.project.use.baseURL });
    await guest.request.post("/api/v1/session/guest");
    const csrf = (await guest.cookies()).find((c) => c.name === "tamka_csrf")?.value ?? "";
    for (const data of [
      { email: `amina-${run}@example.com`, lang: "sw", proficiency: "native", dialect: "Mombasa", note: "I teach at a secondary school. Evenings suit me best.", can_record: true },
      { email: `brian-${run}@example.com`, lang: "sw", proficiency: "fluent", dialect: null, note: null, can_record: false },
    ]) {
      const res = await guest.request.post("/api/v1/reviewer-interest", { headers: { "X-CSRF-Token": csrf }, data: { ...data, consent: true } });
      expect(res.status()).toBe(204);
    }
    await guest.close();
    const email = `e2e-shots-applications-${run}@example.com`;
    grantReviewer(email, "sw", { lead: true });
    context = await signIn(browser, email, testInfo);
  });
  test.afterAll(async () => {
    await context.close();
  });

  for (const colorScheme of ["light", "dark"] as const) {
    for (const viewport of VIEWPORTS) {
      test(`applications and welcome (${viewport.name}, ${colorScheme})`, async () => {
        const page = await context.newPage();
        await page.setViewportSize(viewport.size);
        await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await page.goto("/reviewer/applications?lang=sw");
        await expect(page.getByRole("heading", { level: 1, name: "Reviewer applications" })).toBeVisible();
        await expect(page.locator("article").first()).toBeVisible();
        await page.screenshot({ path: path.join(OUT, `reviewer-applications-${viewport.name}-${colorScheme}.png`), fullPage: true });
        await page.goto("/reviewer?lang=sw&welcome=1");
        await expect(page.getByRole("region", { name: "Welcome to the reviewer desk" })).toBeVisible();
        await page.screenshot({ path: path.join(OUT, `reviewer-welcome-${viewport.name}-${colorScheme}.png`) });
        await page.close();
      });
    }
  }
});

// R-10: word review. A Nandi lead on the Hollis 1909 words (short form and variants on the card),
// a Kiswahili reviewer on the AI candidates with the reject reasons open, and a generated item's
// card with its long prompt template sha256 cut inside the card. Nothing is decided.
test.describe("screenshots: word review", () => {
  test.describe.configure({ mode: "serial" });
  let nandi: BrowserContext;
  let sw: BrowserContext;

  test.beforeAll(async ({ browser }, testInfo) => {
    const run = `${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}`;
    grantReviewer(`e2e-shots-words-nandi-${run}@example.com`, "kln-nandi", { lead: true });
    grantReviewer(`e2e-shots-words-sw-${run}@example.com`, "sw");
    nandi = await signIn(browser, `e2e-shots-words-nandi-${run}@example.com`, testInfo);
    sw = await signIn(browser, `e2e-shots-words-sw-${run}@example.com`, testInfo);
  });
  test.afterAll(async () => {
    await nandi.close();
    await sw.close();
  });

  for (const colorScheme of ["light", "dark"] as const) {
    for (const viewport of VIEWPORTS) {
      test(`word review (${viewport.name}, ${colorScheme})`, async () => {
        const name = (part: string) => path.join(OUT, `reviewer-words${part}-${viewport.name}-${colorScheme}.png`);
        const page = await nandi.newPage();
        await page.setViewportSize(viewport.size);
        await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await page.goto("/reviewer/words?lang=kln-nandi&source=hollis1909");
        await expect(page.getByRole("heading", { level: 2, name: /^Nandi word, / })).toBeVisible();
        await page.screenshot({ path: name(""), fullPage: true });
        await page.close();

        const reviewer = await sw.newPage();
        await reviewer.setViewportSize(viewport.size);
        await reviewer.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await reviewer.goto("/reviewer/words?lang=sw&source=ai-candidate");
        const article = reviewer.locator("article[data-lexeme-id]");
        await expect(article).toBeVisible();
        const reasons = reviewer.getByRole("group", { name: "Why reject it? Press 1 to 4" });
        // Clicked until hydrated (before that the button does nothing).
        await expect(async () => {
          await article.getByRole("button", { name: "Reject" }).click();
          await expect(reasons).toBeVisible({ timeout: 1_000 });
        }).toPass({ timeout: 20_000 });
        await reviewer.screenshot({ path: name("-reject"), fullPage: true });

        // The overflow fix (R-10): a generated item's card, if one is waiting in this run.
        const items = ((await (await reviewer.request.get("/api/v1/reviewer/queue?lang=sw&kind=item&limit=100")).json()) as { tasks: Array<{ id: string }> }).tasks;
        for (const t of items) {
          const detail = (await (await reviewer.request.get(`/api/v1/reviewer/tasks/${t.id}`)).json()) as { provenance?: Record<string, unknown> };
          if (typeof detail.provenance?.prompt_template_sha256 !== "string") continue;
          await reviewer.goto(`/reviewer?lang=sw&task=${t.id}`);
          const copy = reviewer.getByRole("button", { name: "Copy prompt template sha256" });
          await expect(copy).toBeVisible();
          await copy.scrollIntoViewIfNeeded();
          await reviewer.screenshot({ path: path.join(OUT, `reviewer-generated-item-${viewport.name}-${colorScheme}.png`) });
          break;
        }
        await reviewer.close();
      });
    }
  }
});

// R-14: lead lesson sign-off. A Nandi lead's lesson list (lessons waiting) and one lesson on one
// screen with its first item dropped (the reasons open) and the confirm summary. Nothing is sent.
test.describe("screenshots: lesson sign-off", () => {
  test.describe.configure({ mode: "serial" });
  let nandi: BrowserContext;

  test.beforeAll(async ({ browser }, testInfo) => {
    const run = `${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}`;
    grantReviewer(`e2e-shots-signoff-${run}@example.com`, "kln-nandi", { lead: true });
    nandi = await signIn(browser, `e2e-shots-signoff-${run}@example.com`, testInfo);
  });
  test.afterAll(async () => {
    await nandi.close();
  });

  for (const colorScheme of ["light", "dark"] as const) {
    for (const viewport of VIEWPORTS) {
      test(`lesson sign-off (${viewport.name}, ${colorScheme})`, async () => {
        const name = (part: string) => path.join(OUT, `reviewer-lessons${part}-${viewport.name}-${colorScheme}.png`);
        const page = await nandi.newPage();
        await page.setViewportSize(viewport.size);
        await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await page.goto("/reviewer/lessons?lang=kln-nandi&show=pending");
        await expect(page.getByRole("heading", { level: 1, name: "Lesson sign-off" })).toBeVisible();
        await page.screenshot({ path: name(""), fullPage: true });
        await page.goto("/reviewer/lessons/kln-nandi.u16.l01");
        const first = page.getByRole("article").first();
        await expect(first).toBeVisible();
        await expect(async () => {
          await first.getByRole("radio", { name: "Drop" }).check();
          await expect(first.getByRole("checkbox", { name: "Unnatural" })).toBeVisible({ timeout: 1_000 });
        }).toPass({ timeout: 20_000 });
        await first.getByRole("checkbox", { name: "Unnatural" }).check();
        await page.screenshot({ path: name("-signoff"), fullPage: true });
        await page.getByRole("button", { name: /^Approve lesson \(/ }).click();
        await expect(page.getByRole("heading", { name: "Sign off this lesson?" })).toBeVisible();
        await page.screenshot({ path: name("-confirm") });
        await page.close();
      });
    }
  }
});

// A-01: the owner's admin console (overview, people and roles, audit log, reviewer quality, audio)
// for an admin, after a Kiswahili sign-up and a Nandi lead grant so the tables have real rows.
test.describe("screenshots: admin console", () => {
  test.describe.configure({ mode: "serial" });
  let context: BrowserContext;

  test.beforeAll(async ({ browser }, testInfo) => {
    const run = `${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}`;
    const guest = await browser.newContext({ baseURL: testInfo.project.use.baseURL });
    await guest.request.post("/api/v1/session/guest");
    const csrf = (await guest.cookies()).find((c) => c.name === "tamka_csrf")?.value ?? "";
    const offer = await guest.request.post("/api/v1/reviewer-interest", {
      headers: { "X-CSRF-Token": csrf },
      data: { email: `zawadi-${run}@example.com`, lang: "sw", proficiency: "native", dialect: "Nairobi", can_record: true, consent: true },
    });
    expect(offer.status()).toBe(204);
    await guest.close();
    const email = `e2e-shots-admin-${run}@example.com`;
    grantAdmin(email);
    grantReviewer(`e2e-shots-nandi-lead-${run}@example.com`, "kln-nandi", { lead: true });
    context = await signIn(browser, email, testInfo);
  });
  test.afterAll(async () => {
    await context.close();
  });

  const PAGES = [
    { name: "admin-overview", url: "/admin", h1: "Admin console" },
    { name: "admin-people", url: "/admin/people", h1: "People and roles" },
    { name: "admin-audit", url: "/admin/audit", h1: "Audit log" },
    { name: "admin-reviewers", url: "/admin/reviewers", h1: "Reviewer quality" },
    { name: "admin-audio", url: "/admin/audio", h1: "Audio" },
    // M7-03: product analytics and caught errors (real rows from the rest of the e2e run).
    { name: "admin-usage", url: "/admin/usage", h1: "Usage" },
    { name: "admin-errors", url: "/admin/errors", h1: "Errors" },
  ];
  for (const colorScheme of ["light", "dark"] as const) {
    for (const viewport of VIEWPORTS) {
      test(`admin console (${viewport.name}, ${colorScheme})`, async () => {
        const page = await context.newPage();
        await page.setViewportSize(viewport.size);
        await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        for (const shot of PAGES) {
          await page.goto(shot.url);
          await expect(page.getByRole("heading", { level: 1, name: shot.h1 })).toBeVisible();
          await page.screenshot({ path: path.join(OUT, `${shot.name}-${viewport.name}-${colorScheme}.png`), fullPage: true });
        }
        await page.close();
      });
    }
  }
});
