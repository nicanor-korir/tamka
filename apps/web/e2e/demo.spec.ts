/**
 * M7-05 demo recording: the ~90-second walkthrough in the README (GIF) and the MP4, plus the
 * README's still screenshots. It records; it doesn't assert behaviour (every step here is covered
 * by a real spec: journey, lesson, speak, review, trust, quality).
 *
 * Runs only when asked: `DEMO=1 pnpm --filter web exec playwright test --project=demo` against a
 * production build (`pnpm --filter web build` first; playwright.config.ts serves it with
 * `next start` when DEMO is set). In CI: Actions → Demo (`.github/workflows/demo.yml`), which
 * encodes the recording with `scripts/demo_encode.sh` and uploads the `demo-video` and
 * `demo-stills` artifacts.
 *
 * Output (apps/web/demo/): `demo.webm` (1280×800), `demo-timing.json` (where the walkthrough starts
 * in the recording, so the encoder trims the blank first frames), `stills/*.png`.
 *
 * Journey: landing → start Kiswahili → lesson 1 (a listening item with Speak, a typo graded
 * "Almost") → lesson done → the review hub after a month (FSRS) → a review → /lexicon → a word
 * page and its trust badge → /quality → sign in as a Kiswahili reviewer → approve an AI draft.
 *
 * Setup (not recorded): CI has no learner-facing audio, so a Kiswahili reviewer records the words
 * "Habari yako?" and "Asante" through the word recording API from Chromium's fake microphone (a
 * test tone, like e2e/speak.spec.ts). The clips the demo plays are that tone, standing in for a
 * reviewer's recording; the video has no sound. All language text on screen is verified content
 * from content/, except the reviewer desk, which shows a pending AI draft (that's its job) and the
 * learner's deliberate typo.
 */
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Browser, type BrowserContext, type Locator, type Page, type TestInfo } from "@playwright/test";
import { SW, current, enrolGuest, grantReviewer, itemsOf, newestLink, signIn, type ContentItem } from "./helpers";

const OUT = path.resolve(__dirname, "../demo");
const STILLS = path.join(OUT, "stills");
const SIZE = { width: 1280, height: 800 } as const;
const PHONE = { width: 390, height: 844 } as const;
const LESSON = "sw.u01.l01";
/** The listening item where Speak and the "Almost" tip are shown ("Habari yako?", verified). */
const LISTEN_ITEM = "sw.u01.l01.i05";
/** A learner's typo: one letter off, so the server grades it "almost" with "check your spelling". */
const TYPO = "Habari yaku?";
/** Words the setup reviewer records (verified Kiswahili; items that say exactly the word play it). */
const RECORDED_WORDS = ["sw.habari_yako", "sw.asante"];
const SW_ALL = new Map([...SW, ...itemsOf("sw/unit-02-market.json")]);
const API_DIR = path.resolve(__dirname, "../../api");

const csrfOf = async (context: BrowserContext) => (await context.cookies()).find((c) => c.name === "tamka_csrf")?.value ?? "";
const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const exactly = (s: string) => new RegExp(`^\\s*${escapeRe(s)}\\s*$`);

/** One reviewer, granted once per worker run; the demo signs in as them on camera at the end. */
const reviewerEmail = `demo-reviewer-${Date.now()}@example.com`;

/** Records each word in RECORDED_WORDS from the fake microphone, as a consenting sw reviewer. */
async function recordWords(browser: Browser, testInfo: TestInfo): Promise<void> {
  const context = await signIn(browser, reviewerEmail, testInfo);
  try {
    await context.grantPermissions(["microphone"]);
    const page = await context.newPage();
    const csrf = await csrfOf(context);
    const consent = await page.request.post("/api/v1/reviewer/voice-consent", { headers: { "X-CSRF-Token": csrf }, data: { adult: true, training: true } });
    expect(consent.ok(), await consent.text()).toBe(true);
    await page.goto("/");
    for (const word of RECORDED_WORDS) {
      const status = await page.evaluate(
        async ({ id, token }) => {
          const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
          const type = MediaRecorder.isTypeSupported("audio/webm;codecs=opus") ? "audio/webm;codecs=opus" : "audio/webm";
          const rec = new MediaRecorder(stream, { mimeType: type });
          const chunks: Blob[] = [];
          rec.ondataavailable = (e) => chunks.push(e.data);
          rec.start();
          await new Promise((r) => setTimeout(r, 1200));
          await new Promise((r) => {
            rec.onstop = r;
            rec.stop();
          });
          for (const t of stream.getTracks()) t.stop();
          const res = await fetch(`/api/v1/reviewer/lexemes/${encodeURIComponent(id)}/recording`, {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": type, "X-CSRF-Token": token },
            body: new Blob(chunks, { type }),
          });
          return res.status;
        },
        { id: word, token: csrf },
      );
      expect(status, word).toBe(201);
    }
  } finally {
    await context.close();
  }
}

/** Moves a learner's reviews a month into the past (dev CLI; refuses in staging/production). */
function ageCards(learnerId: string, days: number): void {
  execFileSync("uv", ["--directory", API_DIR, "run", "python", "-m", "tamka.dev.age_cards", learnerId, String(days)], {
    env: { ...process.env, ENV: process.env.ENV ?? "test" },
    encoding: "utf8",
  });
}

/**
 * The on-screen overlay: a caption card (bottom left, where the lesson and the app pages have empty
 * margin) and a cursor dot that follows Playwright's mouse, since a recording has no cursor. Kept
 * across navigations in sessionStorage. Hidden for stills. Colours are the design tokens.
 */
function overlayScript(): void {
  type Demo = { caption: (text: string | null) => void; hide: (hidden: boolean) => void };
  const KEY = "tamka-demo-caption";
  const POS = "tamka-demo-cursor";
  let root: HTMLElement | null = null;
  let card: HTMLElement | null = null;
  let dot: HTMLElement | null = null;
  const read = (k: string) => {
    try {
      return sessionStorage.getItem(k);
    } catch {
      return null;
    }
  };
  const write = (k: string, v: string | null) => {
    try {
      if (v == null) sessionStorage.removeItem(k);
      else sessionStorage.setItem(k, v);
    } catch {
      /* private mode: the caption just doesn't survive navigation */
    }
  };
  const mount = () => {
    if (root || !document.body) return;
    root = document.createElement("div");
    root.setAttribute("aria-hidden", "true");
    root.setAttribute("data-demo-overlay", "");
    root.style.cssText = "position:fixed;inset:0;pointer-events:none;z-index:2147483647;";
    card = document.createElement("div");
    card.style.cssText = [
      "position:absolute;left:20px;bottom:20px;max-width:300px;padding:14px 18px;",
      "background:var(--ink);color:var(--surface);border-radius:var(--radius-md);",
      "font-family:var(--font-sans);font-size:17px;line-height:1.35;font-weight:600;",
      "box-shadow:var(--shadow-sheet);transition:opacity 200ms ease;",
    ].join("");
    dot = document.createElement("div");
    dot.style.cssText = [
      "position:absolute;left:0;top:0;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;",
      "background:var(--clay);opacity:0.55;border:2px solid var(--surface);",
      "transition:transform 260ms ease, opacity 200ms ease;",
    ].join("");
    root.append(card, dot);
    document.body.append(root);
    const pos = (read(POS) ?? "640,400").split(",").map(Number);
    dot.style.transform = `translate(${pos[0]}px, ${pos[1]}px)`;
    render();
  };
  const render = () => {
    if (!card) return;
    const text = read(KEY);
    card.textContent = text ?? "";
    card.style.opacity = text ? "1" : "0";
  };
  const api: Demo = {
    caption: (text) => {
      write(KEY, text);
      mount();
      render();
    },
    hide: (hidden) => {
      mount();
      if (root) root.style.visibility = hidden ? "hidden" : "visible";
    },
  };
  (window as unknown as { __tamkaDemo: Demo }).__tamkaDemo = api;
  window.addEventListener("mousemove", (e) => {
    write(POS, `${e.clientX},${e.clientY}`);
    if (dot) dot.style.transform = `translate(${e.clientX}px, ${e.clientY}px)`;
  });
  window.addEventListener("mousedown", () => {
    if (dot) dot.style.opacity = "0.9";
  });
  window.addEventListener("mouseup", () => {
    if (dot) dot.style.opacity = "0.55";
  });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount);
  else mount();
}

type DemoWindow = { __tamkaDemo?: { caption: (text: string | null) => void; hide: (hidden: boolean) => void } };
const caption = (page: Page, text: string | null) => page.evaluate((t) => (window as unknown as DemoWindow).__tamkaDemo?.caption(t), text);
const beat = (page: Page, ms = 900) => page.waitForTimeout(ms);

/** A viewport screenshot for the README, without the overlay. */
async function still(page: Page, name: string): Promise<void> {
  await page.evaluate(() => (window as unknown as DemoWindow).__tamkaDemo?.hide(true));
  await page.screenshot({ path: path.join(STILLS, `${name}.png`) });
  await page.evaluate(() => (window as unknown as DemoWindow).__tamkaDemo?.hide(false));
}

/** Scrolls an element to the top of the viewport, smoothly, so the motion shows in the video. */
async function glideTo(page: Page, target: Locator, ms = 1_200): Promise<void> {
  await target.evaluate((el) => el.scrollIntoView({ behavior: "smooth", block: "start" }));
  await page.waitForTimeout(ms);
}

const feedbackSheet = (page: Page) => page.locator(".tk-feedback");

async function pickOption(page: Page, text: string): Promise<void> {
  const answers = page.getByRole("group", { name: "Answers", exact: true });
  await answers.getByRole("button").filter({ has: page.locator("span", { hasText: exactly(text) }) }).first().click();
}

async function checkAndContinue(page: Page, { linger = 900 }: { linger?: number } = {}): Promise<void> {
  await page.getByRole("button", { name: "Check", exact: true }).click();
  await expect(feedbackSheet(page)).toHaveCount(1);
  await beat(page, linger);
  await feedbackSheet(page).getByRole("button", { name: "Continue", exact: true }).click();
  await expect(feedbackSheet(page)).toHaveCount(0);
}

/** Answers the current item with visible clicks and typing, right, per content/ (the source of truth). */
async function answerItem(page: Page, items: Map<string, ContentItem>): Promise<void> {
  const { id, type } = await current(page);
  const item = items.get(id);
  if (!item) throw new Error(`${id} isn't in the content files`);
  const { answer } = item;
  await beat(page, 600);
  if (type === "choose_meaning" || type === "choose_target") {
    await pickOption(page, answer.options![answer.correct!]!);
  } else if (type === "listen_type") {
    await page.getByLabel("Your answer", { exact: true }).click();
    await page.getByLabel("Your answer", { exact: true }).pressSequentially(answer.accepted![0]!, { delay: 70 });
  } else if (type === "match_pairs") {
    for (const [l, r] of answer.pairs!) {
      await page.locator('button[data-side="left"]').filter({ has: page.locator("[data-text]", { hasText: exactly(l) }) }).click();
      await page.locator('button[data-side="right"]').filter({ has: page.locator("[data-text]", { hasText: exactly(r) }) }).click();
      await beat(page, 250);
    }
  } else {
    throw new Error(`unexpected item type ${type}`);
  }
  await checkAndContinue(page);
}

/** The listening item: Speak (record, stop, play both), then the typo graded "Almost". */
async function listenWithSpeak(page: Page): Promise<void> {
  await caption(page, "Listening item. Speak records you and plays your take next to the clip. Nothing is uploaded.");
  await beat(page, 1_200);
  await page.getByRole("button", { name: "Speak", exact: true }).click();
  const panel = page.locator("[data-speak]");
  await expect(panel.getByRole("heading", { level: 2, name: "Say it yourself" })).toBeVisible();
  await beat(page, 800);
  await panel.getByRole("button", { name: "Record", exact: true }).click();
  await beat(page, 1_600);
  await panel.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(panel).toHaveAttribute("data-phase", "recorded");
  await panel.getByRole("button", { name: "Play your take", exact: true }).click();
  await beat(page, 900);
  await panel.getByRole("button", { name: /^Play the (native )?clip/ }).click();
  await beat(page, 1_000);
  await still(page, "lesson-speak-desktop-light");

  await caption(page, "A one-letter typo: graded “Almost”, accepted with a tip. The server re-grades every answer.");
  const input = page.getByLabel("Your answer", { exact: true });
  await input.click();
  await input.pressSequentially(TYPO, { delay: 90 });
  await page.getByRole("button", { name: "Check", exact: true }).click();
  await expect(feedbackSheet(page)).toHaveCount(1);
  await expect(feedbackSheet(page)).toContainText("Almost");
  await feedbackSheet(page).scrollIntoViewIfNeeded();
  await beat(page, 2_400);
  await still(page, "lesson-almost-desktop-light");
  await feedbackSheet(page).getByRole("button", { name: "Continue", exact: true }).click();
  await expect(feedbackSheet(page)).toHaveCount(0);
}

test.describe("M7-05 demo walkthrough", () => {
  test.beforeAll(async ({ browser }, testInfo) => {
    mkdirSync(STILLS, { recursive: true });
    grantReviewer(reviewerEmail, "sw");
    await recordWords(browser, testInfo);
  });

  test("the walkthrough, recorded", async ({ browser }, testInfo) => {
    test.setTimeout(360_000);
    const context = await browser.newContext({
      baseURL: testInfo.project.use.baseURL,
      viewport: SIZE,
      colorScheme: "light",
      recordVideo: { dir: path.join(OUT, "raw"), size: SIZE },
    });
    await context.grantPermissions(["microphone"]);
    await context.addInitScript(overlayScript);
    const page = await context.newPage();
    const recordingStarted = Date.now();

    // 1. Landing.
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const walkthroughStarts = Date.now();
    await caption(page, "Tamka: short, voice-first lessons in Kenyan languages, checked by native speakers.");
    await beat(page, 2_200);
    await still(page, "landing-desktop-light");
    const pipeline = page.getByRole("heading", { name: /^AI you can check/ }).first();
    await caption(page, "AI drafts are grounded, auto-checked, then approved by a native speaker before any learner sees them.");
    await glideTo(page, pipeline, 2_800);
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
    await beat(page, 800);

    // 2. Onboarding: Kiswahili, a goal, the first lesson.
    await caption(page, "Start as a guest: pick a language and a goal.");
    await page.getByRole("banner").getByRole("link", { name: "Get started", exact: true }).click();
    await page.waitForURL("**/start");
    await beat(page, 700);
    await page.getByRole("button", { name: /Kiswahili/ }).click();
    await beat(page, 500);
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await page.getByRole("button", { name: /Family & heritage/ }).click();
    await beat(page, 500);
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await beat(page, 500);
    await page.getByRole("button", { name: "Start first lesson", exact: true }).click();
    await page.waitForURL(`**/lesson/${LESSON}`);

    // 3. Lesson 1: every answer by click or typing; the listening item gets the Speak panel.
    await caption(page, "Every item is native-verified, with its badge. Answers are graded on the server.");
    // Every answer is accepted (the typo is "almost"), so nothing is re-queued: one pass.
    const lessonItems = [...SW.keys()].filter((id) => id.startsWith(`${LESSON}.`)).length;
    for (let i = 0; i < lessonItems; i++) {
      const { id } = await current(page);
      if (i === 0) {
        await beat(page, 600);
        await still(page, "lesson-desktop-light");
      }
      if (id === LISTEN_ITEM) {
        await listenWithSpeak(page);
        await caption(page, "Every item is native-verified, with its badge. Answers are graded on the server.");
      } else {
        await answerItem(page, SW);
      }
    }

    // 4. Lesson complete: XP, accuracy, the new words and when FSRS brings each back.
    await page.waitForURL(`**/lesson/${LESSON}/done`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await caption(page, "Lesson done: XP, accuracy, and when each new word comes back for review.");
    await beat(page, 2_600);
    await still(page, "lesson-done-desktop-light");

    // 5. A month later (dev CLI ages the cards): the review hub and its "Why now?" curve.
    const me = (await (await page.request.get("/api/v1/me")).json()) as { id: string };
    ageCards(me.id, 30);
    await page.goto("/review?lang=sw");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await caption(page, "A month later: FSRS predicts which words are fading. “Why now?” shows the forgetting curve.");
    await beat(page, 2_800);
    await still(page, "review-hub-desktop-light");
    await page.getByRole("link", { name: /^Start review/ }).click();
    await page.waitForURL((url) => url.pathname === "/review/session");
    await caption(page, "Reviews reuse the lesson player.");
    for (let i = 0; i < 2; i++) await answerItem(page, SW_ALL);

    // 6. Lexicon → a word page → its trust badge.
    await page.goto("/lexicon");
    await caption(page, "The lexicon: verified words only, each with its provenance.");
    const search = page.getByRole("searchbox", { name: "Search the lexicon", exact: true });
    await expect(async () => {
      await search.fill("");
      await search.pressSequentially("asante", { delay: 80 });
      await expect(page).toHaveURL((url) => url.searchParams.get("q") === "asante", { timeout: 2_000 });
    }).toPass({ timeout: 20_000 });
    const words = page.getByRole("region", { name: "Words", exact: true });
    await beat(page, 1_200);
    await words.getByRole("link", { name: "Asante", exact: true }).click();
    await page.waitForURL("**/lexicon/sw.asante");
    await expect(page.getByRole("heading", { level: 1, name: "Asante" })).toBeVisible();
    await beat(page, 900);
    await page.getByRole("button", { name: /: what does this mean\?$/ }).first().click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await caption(page, "Tap a badge: who checked it (counts, never names) and where it came from.");
    await beat(page, 2_600);
    await still(page, "word-badge-desktop-light");
    await page.keyboard.press("Escape");

    // 7. /quality: the measured numbers.
    await page.goto("/quality");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await caption(page, "/quality: what we measured, in the open. Frozen test sets, 95% intervals.");
    await beat(page, 1_800);
    await still(page, "quality-desktop-light");
    await caption(page, "Kiswahili → Kalenjin, public held-out set: LLM + lexicon RAG 13.6 chrF++ vs a dictionary floor of 11.3.");
    await glideTo(page, page.getByRole("heading", { name: "Translation", exact: true }).first(), 3_000);
    await caption(page, "Does the AI know the words? Kiswahili 22 of 23. Nandi 0 of 5: four “I don't know”, one confident wrong answer.");
    await glideTo(page, page.getByRole("heading", { name: "Does the AI know the words?", exact: true }).first(), 3_600);
    await still(page, "quality-probe-desktop-light");

    // 8. The reviewer desk: sign in as a Kiswahili reviewer, approve an AI draft.
    await caption(page, "Native speakers review in the browser. Sign-in is a magic link.");
    await page.goto("/save?intent=login");
    await page.getByLabel("Email", { exact: true }).pressSequentially(reviewerEmail, { delay: 25 });
    await page.getByRole("button", { name: "Send me a link", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Check your email" })).toBeVisible();
    await beat(page, 1_000);
    await expect.poll(() => newestLink(reviewerEmail), { timeout: 10_000 }).not.toBeNull();
    await page.goto(newestLink(reviewerEmail)!);
    await page.waitForURL((url) => url.pathname !== "/auth/callback");

    const queue = (await (await page.request.get("/api/v1/reviewer/queue?lang=sw&kind=item&limit=100")).json()) as {
      tasks: Array<{ id: string; item_id: string | null }>;
    };
    const draft = queue.tasks.find((t) => /\.g[0-9a-f]+\.\d+$/.test(t.item_id ?? "")) ?? queue.tasks[0];
    expect(draft, "an open Kiswahili item task").toBeTruthy();
    await page.goto(`/reviewer?lang=sw&task=${draft!.id}`);
    const card = page.locator(`article[data-task-id="${draft!.id}"]`);
    await expect(card).toBeVisible();
    await caption(page, "The reviewer desk: an AI-drafted item waiting for a Kiswahili speaker.");
    await beat(page, 2_200);
    await still(page, "reviewer-desk-desktop-light");
    await caption(page, "Its provenance (model, prompt hash, retrieved words) and the automatic checks it passed.");
    await glideTo(page, card.getByRole("heading", { name: "Where it came from", exact: true }), 3_000);
    await still(page, "reviewer-checks-desktop-light");
    await caption(page, "Approve (A), correct (E) or reject with a reason (R). Two approvals verify it.");
    await card.getByRole("button", { name: /^Approve/ }).click();
    const notice = page.getByRole("main").locator(".tk-banner");
    await expect(notice).toContainText("Approved");
    await notice.evaluate((el) => el.scrollIntoView({ behavior: "smooth", block: "center" }));
    await beat(page, 2_600);

    // Close on the landing page (the desk has moved on to the next pending task by now).
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await caption(page, "Tamka · tamka.nicanor.xyz · github.com/nicanor-korir/tamka");
    await beat(page, 3_000);

    const video = page.video();
    await context.close();
    await video!.saveAs(path.join(OUT, "demo.webm"));
    writeFileSync(
      path.join(OUT, "demo-timing.json"),
      `${JSON.stringify({ start_s: Math.max(0, (walkthroughStarts - recordingStarted) / 1000 - 0.2), recorded_s: (Date.now() - recordingStarted) / 1000 }, null, 2)}\n`,
    );
  });

});

// Dark-mode and phone stills for the README (no video, no overlay).
test.describe("M7-05 README stills", () => {
  test("dark and phone", async ({ browser }, testInfo) => {
    mkdirSync(STILLS, { recursive: true });
    test.setTimeout(120_000);
    for (const [scheme, viewport, suffix] of [
      ["dark", SIZE, "desktop-dark"],
      ["light", PHONE, "phone-light"],
      ["dark", PHONE, "phone-dark"],
    ] as const) {
      const context = await browser.newContext({ baseURL: testInfo.project.use.baseURL, viewport, colorScheme: scheme, reducedMotion: "reduce" });
      const page = await context.newPage();
      await page.goto("/");
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await page.screenshot({ path: path.join(STILLS, `landing-${suffix}.png`) });
      await page.goto("/quality");
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await page.screenshot({ path: path.join(STILLS, `quality-${suffix}.png`) });
      await page.goto("/lexicon/sw.asante");
      await expect(page.getByRole("heading", { level: 1, name: "Asante" })).toBeVisible();
      await page.screenshot({ path: path.join(STILLS, `word-${suffix}.png`) });
      await enrolGuest(page, "sw");
      await page.goto(`/lesson/${LESSON}`);
      await current(page);
      await page.screenshot({ path: path.join(STILLS, `lesson-${suffix}.png`) });
      await context.close();
    }
  });
});
