/**
 * M7-06 Speak (self-compare), end to end with Chromium's fake microphone (playwright.config.ts).
 * A learner records themselves on a lesson item with a native clip, stops, plays their take and the
 * clip, with the keyboard only, and no request carries audio (CLAUDE.md rule 5). A blocked
 * microphone says so and the lesson goes on; a browser without MediaRecorder hides Speak.
 *
 * Setup: CI has no learner-facing clips, so a Kiswahili reviewer first records sw.u01.l02.i01
 * ("Unaitwa nani?", verified) through the M7-08 item recording API, which makes it a native clip
 * for every learner. Only that setup uploads audio; the learner part watches every request.
 */
import path from "node:path";
import { expect, test, type Browser, type BrowserContext, type Page, type Request, type TestInfo } from "@playwright/test";
import { SW, answerByKeyboard, current, enrolGuest, expectNoAxeViolations, grantReviewer, optionTexts, signIn } from "./helpers";

const LESSON = "sw.u01.l02";
const ITEM = "sw.u01.l02.i01"; // choose_meaning "Unaitwa nani?"
const OUT = path.resolve(__dirname, "../screenshots");

const csrfOf = async (context: BrowserContext) => (await context.cookies()).find((c) => c.name === "tamka_csrf")?.value ?? "";

/** Gives a native clip to ITEM, recorded from the fake microphone by a consenting sw reviewer. */
async function recordNativeClip(browser: Browser, testInfo: TestInfo): Promise<void> {
  const email = `e2e-speak-${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
  grantReviewer(email, "sw");
  const context = await signIn(browser, email, testInfo);
  try {
    const page = await context.newPage();
    const served = (await (await page.request.get(`/api/v1/lessons/${LESSON}`)).json()) as { items: Array<{ id: string; audio_url?: string | null }> };
    if (served.items.find((i) => i.id === ITEM)?.audio_url) return; // a retry: already recorded
    await context.grantPermissions(["microphone"]);
    const csrf = await csrfOf(context);
    const consent = await page.request.post("/api/v1/reviewer/voice-consent", { headers: { "X-CSRF-Token": csrf }, data: { adult: true, training: true } });
    expect(consent.ok(), await consent.text()).toBe(true);
    await page.goto("/");
    const status = await page.evaluate(
      async ({ item, token }) => {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        const type = MediaRecorder.isTypeSupported("audio/webm;codecs=opus") ? "audio/webm;codecs=opus" : "audio/webm";
        const rec = new MediaRecorder(stream, { mimeType: type });
        const chunks: Blob[] = [];
        rec.ondataavailable = (e) => chunks.push(e.data);
        rec.start();
        await new Promise((r) => setTimeout(r, 1500));
        await new Promise((r) => {
          rec.onstop = r;
          rec.stop();
        });
        for (const t of stream.getTracks()) t.stop();
        const res = await fetch(`/api/v1/reviewer/items/${encodeURIComponent(item)}/recording`, {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": type, "X-CSRF-Token": token },
          body: new Blob(chunks, { type }),
        });
        return res.status;
      },
      { item: ITEM, token: csrf },
    );
    expect(status).toBe(201);
  } finally {
    await context.close();
  }
}

/** Every request from the context (pages and service worker); fails on anything carrying audio. */
function watchRequests(context: BrowserContext): Request[] {
  const seen: Request[] = [];
  context.on("request", (r) => seen.push(r));
  return seen;
}

const AUDIO_MAGIC = [
  [0x1a, 0x45, 0xdf, 0xa3], // WebM / Matroska
  [0x4f, 0x67, 0x67, 0x53], // Ogg
];

function expectNoAudioSent(requests: Request[]): void {
  for (const r of requests) {
    // GETs only download (pages, scripts in `next dev` named after their files, the native clip).
    if (r.method() === "GET" || r.method() === "HEAD") continue;
    expect(r.url(), "no recording endpoint").not.toMatch(/\/record|\/voice/);
    const type = r.headers()["content-type"] ?? "";
    expect(type, `${r.method()} ${r.url()}`).not.toMatch(/^(audio|video)\/|multipart\/form-data|application\/octet-stream/);
    const body = r.postDataBuffer();
    if (!body) continue;
    const isMp4 = body.length > 8 && body.subarray(4, 8).toString("latin1") === "ftyp";
    const magic = AUDIO_MAGIC.some((m) => m.every((b, i) => body[i] === b));
    expect(magic || isMp4, `${r.method()} ${r.url()} carries audio`).toBe(false);
  }
}

/**
 * Answers ITEM (choose_meaning) correctly by keyboard with the Speak panel open. (answerByKeyboard
 * reads the one `role=status` on the page; the panel has its own.) Grading is unchanged by Speak.
 */
async function answerItem(page: Page): Promise<void> {
  const { answer } = SW.get(ITEM)!;
  const texts = await optionTexts(page);
  const index = texts.indexOf(answer.options![answer.correct!]!);
  expect(index).toBeGreaterThanOrEqual(0);
  await page.locator("main h1").focus();
  await page.keyboard.press(String(index + 1));
  await page.keyboard.press("Enter");
  const sheet = page.locator(".tk-feedback");
  await expect(sheet).toHaveCount(1);
  await expect(sheet).not.toContainText("Not quite");
}

/** Opens the lesson and answers by keyboard until ITEM shows. */
async function openItem(page: Page): Promise<void> {
  await page.goto(`/lesson/${LESSON}`);
  await expect(page.locator("main[data-item-id]")).toBeVisible();
  for (let i = 0; i < 8 && (await current(page)).id !== ITEM; i++) await answerByKeyboard(page, SW);
  expect((await current(page)).id).toBe(ITEM);
}

test.describe("M7-06 Speak", () => {
  test.describe.configure({ mode: "serial" });

  test.beforeAll(async ({ browser }, testInfo) => {
    await recordNativeClip(browser, testInfo);
  });

  test("record, stop, play your take and the native clip, keyboard only; nothing uploaded", async ({ browser }, testInfo) => {
    const context = await browser.newContext({ baseURL: testInfo.project.use.baseURL });
    await context.grantPermissions(["microphone"]);
    const page = await context.newPage();
    await enrolGuest(page, "sw");
    await openItem(page);
    const requests = watchRequests(context);

    const speak = page.getByRole("button", { name: "Speak", exact: true });
    await speak.focus();
    await page.keyboard.press("Enter");
    const panel = page.locator("[data-speak]");
    await expect(panel.getByRole("heading", { level: 2, name: "Say it yourself" })).toBeVisible();
    await expect(panel).toContainText("Your recording stays on this device. Tamka never uploads or keeps it.");
    const record = panel.getByRole("button", { name: "Record", exact: true });
    await expect(record).toBeFocused();
    await expectNoAxeViolations(page, "[data-speak]");

    await page.keyboard.press("Enter");
    await expect(panel.getByText(/Recording: \d+ of 10 seconds/)).toBeVisible();
    await expect(panel.getByRole("status")).toContainText("Recording");
    await page.waitForTimeout(1_500);
    await expect(panel.getByRole("button", { name: "Stop", exact: true })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(panel).toHaveAttribute("data-phase", "recorded");
    await expect(panel.getByRole("status")).toHaveText("Stopped. Play your take, then the clip, to compare.");

    const take = panel.getByRole("button", { name: "Play your take", exact: true });
    await expect(take).toBeFocused();
    await page.keyboard.press("Enter");
    await page.keyboard.press("Tab");
    await expect(panel.getByRole("button", { name: "Play the native clip", exact: true })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(panel.getByRole("alert")).toHaveCount(0);
    await expectNoAxeViolations(page, "[data-speak]");

    // The take is an in-memory blob: nothing in localStorage or IndexedDB holds audio.
    const stored = await page.evaluate(() => Object.keys(localStorage).filter((k) => /speak|record|take|audio/i.test(k)));
    expect(stored).toEqual([]);

    for (const [viewport, colorScheme] of [
      [{ width: 1440, height: 900 }, "light"],
      [{ width: 390, height: 844 }, "dark"],
    ] as const) {
      await page.setViewportSize(viewport);
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await page.screenshot({ path: path.join(OUT, `lesson-speak-${viewport.width < 500 ? "phone" : "desktop"}-${colorScheme}.png`), fullPage: true });
    }

    // Grading is unchanged: answer the item as usual (Speak sent no attempt).
    expect(requests.filter((r) => r.url().endsWith("/api/v1/attempts"))).toHaveLength(0);
    await answerItem(page);
    expect(requests.length).toBeGreaterThan(0); // the watcher saw traffic (the attempt, the clip)
    expectNoAudioSent(requests);
    await context.close();
  });

  test("a blocked microphone says so, and the lesson carries on", async ({ browser }, testInfo) => {
    const context = await browser.newContext({ baseURL: testInfo.project.use.baseURL });
    await context.addInitScript(() => {
      navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException("Permission denied", "NotAllowedError"));
    });
    const page = await context.newPage();
    await enrolGuest(page, "sw");
    await openItem(page);
    await page.getByRole("button", { name: "Speak", exact: true }).click();
    const panel = page.locator("[data-speak]");
    await panel.getByRole("button", { name: "Record", exact: true }).click();
    const alert = panel.getByRole("alert");
    await expect(alert).toContainText("Microphone is blocked");
    await expect(alert).toContainText("Allow microphone access for this site");
    await expect(alert).toContainText("You can carry on with the lesson without it.");
    await expectNoAxeViolations(page, "[data-speak]");

    await answerItem(page);
    await context.close();
  });

  test("no MediaRecorder: no Speak button, and the item works", async ({ browser }, testInfo) => {
    const context = await browser.newContext({ baseURL: testInfo.project.use.baseURL });
    await context.addInitScript(() => {
      Object.defineProperty(window, "MediaRecorder", { value: undefined, configurable: true });
    });
    const page = await context.newPage();
    await enrolGuest(page, "sw");
    await openItem(page);
    await expect(page.getByRole("button", { name: /Play Unaitwa nani/ })).toBeVisible();
    await expect(page.getByRole("button", { name: "Speak", exact: true })).toHaveCount(0);
    await answerByKeyboard(page, SW);
    await context.close();
  });
});
