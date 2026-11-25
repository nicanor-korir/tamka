/** Shared e2e helpers: course answers from content/ (the source of truth), keyboard answering, axe. */
import { execFileSync } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Browser, type BrowserContext, type Locator, type Page, type TestInfo } from "@playwright/test";

export interface ContentItem {
  id: string;
  type: string;
  answer: { options?: string[]; correct?: number; accepted?: string[]; pairs?: Array<[string, string]> };
}
interface Unit {
  lessons: Array<{ id: string; items: ContentItem[] }>;
}

const CONTENT = path.resolve(__dirname, "../../../content");
export function itemsOf(file: string): Map<string, ContentItem> {
  const unit = JSON.parse(readFileSync(path.join(CONTENT, file), "utf8")) as Unit;
  return new Map(unit.lessons.flatMap((l) => l.items).map((i) => [i.id, i]));
}
export const SW = itemsOf("sw/unit-01-greetings.json");
export const KI = itemsOf("ki/unit-01-greetings.json");

export const player = (page: Page) => page.locator("main[data-item-id]");
export const feedback = (page: Page) => page.getByRole("status");

/** The current item's id and type, once the player shows one. */
export async function current(page: Page): Promise<{ id: string; type: string }> {
  const main = player(page);
  await expect(main).toBeVisible();
  return { id: (await main.getAttribute("data-item-id"))!, type: (await main.getAttribute("data-item-type"))! };
}

/** The option texts in the order shown (the server shuffles them). */
export async function optionTexts(page: Page): Promise<string[]> {
  const buttons = await page.getByRole("group", { name: "Answers", exact: true }).getByRole("button").all();
  return Promise.all(buttons.map(async (b) => (await b.locator("span").first().textContent()) ?? ""));
}

/**
 * Answers the current item correctly with the keyboard only, then continues. With
 * `{ advance: false }` it stops on the feedback sheet (e.g. to report the item).
 */
export async function answerByKeyboard(
  page: Page,
  items: Map<string, ContentItem>,
  { advance = true, slow = false }: { advance?: boolean; slow?: boolean } = {},
): Promise<string> {
  const { id, type } = await current(page);
  const item = items.get(id);
  if (!item) throw new Error(`${id} isn't in the content file`);
  const { answer } = item;
  // `slow`: answer after 2.5 s. Faster than 2 s (5 s typed) is rated Easy, which takes a new card
  // straight past FSRS's learning steps; a slow correct answer is Good and keeps it in one.
  if (slow) await page.waitForTimeout(2_500);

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
  // The feedback sheet itself, not just any status: on a resumed run the "Picking up where you
  // left off" note is a status too, visible before the server has answered.
  await expect(page.locator(".tk-feedback")).toHaveCount(1);
  await expect(feedback(page)).toBeVisible();
  await expect(feedback(page)).not.toContainText("Not quite");
  if (!advance) return type;
  await page.keyboard.press("Enter");
  // Wait for the sheet to go, so the next read sees the next item.
  await expect(page.locator(".tk-feedback")).toHaveCount(0);
  return type;
}

/** axe on the whole page, or only inside `include` (e.g. an open modal sheet: the page behind is inert). */
export async function expectNoAxeViolations(page: Page, include?: string) {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const builder = new AxeBuilder({ page });
  if (include) builder.include(include);
  const results = await builder.analyze();
  expect(results.violations, JSON.stringify(results.violations.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target) })), null, 2)).toEqual([]);
}


/** Starts a guest and enrols it through the API (same cookies as the page), skipping the onboarding UI. */
export async function enrolGuest(page: Page, lang = "sw"): Promise<void> {
  const guest = await page.request.post("/api/v1/session/guest");
  expect(guest.ok()).toBe(true);
  const csrf = (await page.context().cookies()).find((c) => c.name === "tamka_csrf")?.value;
  expect(csrf).toBeTruthy();
  const res = await page.request.post("/api/v1/enrolments", {
    headers: { "X-CSRF-Token": csrf! },
    data: { lang, goal: "family", daily_min: 10, level: "new", timezone: "Africa/Nairobi" },
  });
  expect(res.ok()).toBe(true);
}

/**
 * Magic-link emails: the API runs with EMAIL_PROVIDER=console and EMAIL_OUTBOX_DIR=e2e/.outbox
 * (playwright.config.ts) and writes each email there as `{to, subject, text, html, link}`.
 */
export const OUTBOX = path.resolve(__dirname, ".outbox");

/** The newest magic link sent to `email`, or null. File names start with a timestamp: name order is send order. */
export function newestLink(email: string): string | null {
  let files: string[];
  try {
    files = readdirSync(OUTBOX)
      .filter((f) => f.endsWith(".json"))
      .sort();
  } catch {
    return null;
  }
  const links = files
    .map((f) => JSON.parse(readFileSync(path.join(OUTBOX, f), "utf8")) as { to: string; link?: string })
    .filter((m) => m.to.toLowerCase() === email.toLowerCase() && m.link)
    .map((m) => m.link!);
  return links.at(-1) ?? null;
}

export interface OutboxEmail {
  to: string;
  subject: string;
  text: string;
  html: string;
  link: string | null;
}

/** Every email sent to `email` so far (P7: thank-you, owner notice, invitation, decline), oldest first. */
export function emailsTo(email: string): OutboxEmail[] {
  let files: string[];
  try {
    files = readdirSync(OUTBOX)
      .filter((f) => f.endsWith(".json"))
      .sort();
  } catch {
    return [];
  }
  return files
    .map((f) => JSON.parse(readFileSync(path.join(OUTBOX, f), "utf8")) as OutboxEmail)
    .filter((m) => m.to.toLowerCase() === email.toLowerCase());
}

const API_DIR = path.resolve(__dirname, "../../api");

/** Grants `email` a reviewer role with the admin CLI (`uv run python -m tamka.admin grant …`). */
export function grantReviewer(email: string, lang: string, { lead = false }: { lead?: boolean } = {}): void {
  const args = ["--directory", API_DIR, "run", "python", "-m", "tamka.admin", "grant", email, "reviewer", "--lang", lang];
  if (lead) args.push("--lead");
  execFileSync("uv", args, { stdio: "pipe" });
}

/** Makes `email` an admin with the admin CLI (`uv run python -m tamka.admin grant <email> admin`; A-01). */
export function grantAdmin(email: string): void {
  execFileSync("uv", ["--directory", API_DIR, "run", "python", "-m", "tamka.admin", "grant", email, "admin"], { stdio: "pipe" });
}

/** Records a nightly job's run with the admin CLI (A8, C-01: `python -m tamka.admin heartbeat …`), as backup.sh and the export do. */
export function heartbeat(job: "backup" | "export", status: "ok" | "failed", detail: string): void {
  execFileSync("uv", ["--directory", API_DIR, "run", "python", "-m", "tamka.admin", "heartbeat", job, status, detail], { stdio: "pipe" });
}

/** A browser context signed in as `email` via the magic-link outbox (same flow as journey.spec.ts). */
export async function signIn(browser: Browser, email: string, testInfo: TestInfo): Promise<BrowserContext> {
  const context = await browser.newContext({ baseURL: testInfo.project.use.baseURL });
  const page = await context.newPage();
  await page.goto("/save?intent=login");
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByRole("button", { name: "Send me a link", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Check your email" })).toBeVisible();
  await expect.poll(() => newestLink(email), { timeout: 10_000 }).not.toBeNull();
  await page.goto(newestLink(email)!);
  await page.waitForURL((url) => url.pathname !== "/auth/callback");
  const me = (await (await page.request.get("/api/v1/me")).json()) as { kind: string };
  expect(me.kind).toBe("user");
  await page.close();
  return context;
}

/**
 * Makes a pending lesson servable the way the product does: a lead native reviewer for its language
 * approves every open task of the lesson and of its pending words (a lead's approval counts as two;
 * items are only served once their words are verified, M7-07). Only for the throwaway e2e
 * database; content/ is untouched. Gĩkũyũ is pending since the owner's trust audit (R-01), and the
 * ĩ/ũ tests (CLAUDE.md rule 4) still need a Gĩkũyũ lesson. Idempotent: approved tasks leave the queue.
 */
export async function approveLesson(browser: Browser, testInfo: TestInfo, lang: string, lessonId: string): Promise<void> {
  const email = `e2e-lead-${lang}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
  grantReviewer(email, lang, { lead: true });
  const context = await signIn(browser, email, testInfo);
  try {
    const csrf = (await context.cookies()).find((c) => c.name === "tamka_csrf")?.value;
    expect(csrf).toBeTruthy();
    const queue = await context.request.get(`/api/v1/reviewer/queue?lang=${encodeURIComponent(lang)}&limit=100`);
    expect(queue.ok()).toBe(true);
    const tasks = ((await queue.json()) as { tasks: Array<{ id: string; item_id: string | null; lexeme_id?: string | null }> }).tasks;
    const itemTasks = tasks.filter((t) => t.item_id?.startsWith(`${lessonId}.`));
    // Items are only served once every word they practise is verified too (M7-07), so the lead
    // also approves the lesson's pending words.
    const words = new Set<string>();
    for (const task of itemTasks) {
      const detail = await context.request.get(`/api/v1/reviewer/tasks/${task.id}`);
      if (!detail.ok()) continue;
      for (const lx of ((await detail.json()) as { lexemes: Array<{ id: string; trust?: string }> }).lexemes) if (lx.trust !== "verified") words.add(lx.id);
    }
    const wordTasks = tasks.filter((t) => t.lexeme_id != null && words.has(t.lexeme_id));
    for (const task of [...itemTasks, ...wordTasks]) {
      const res = await context.request.post(`/api/v1/reviewer/tasks/${task.id}/decision`, {
        headers: { "X-CSRF-Token": csrf! },
        data: { decision: "approve", dialect: "standard", reasons: [] },
      });
      // 409: another worker approved it first.
      expect([200, 409]).toContain(res.status());
    }
  } finally {
    await context.close();
  }
}

/** M7-08: a reviewer task detail with the recorder fields (GET /reviewer/tasks/{id}). */
export interface VoiceTaskDetail {
  task: { id: string };
  item: { id: string; audio_source: string | null };
  voice: { needs_audio: boolean; text: string | null; consent: boolean; recording: { id: string } | null };
}

/** The first open task of ki.u01.l02 whose item needs audio. */
export async function recordableTask(page: Page): Promise<VoiceTaskDetail> {
  const res = await page.request.get("/api/v1/reviewer/queue?lang=ki&kind=item&limit=100");
  expect(res.ok()).toBe(true);
  const tasks = ((await res.json()) as { tasks: Array<{ id: string; item_id: string | null }> }).tasks;
  for (const t of tasks.filter((x) => x.item_id?.startsWith("ki.u01.l02."))) {
    const detail = (await (await page.request.get(`/api/v1/reviewer/tasks/${t.id}`)).json()) as VoiceTaskDetail;
    if (detail.voice?.needs_audio && detail.voice.text) return detail;
  }
  throw new Error("no open ki.u01.l02 task with audio");
}

/**
 * Finishes a lesson through the API, as this page's guest (design pass screenshots: a returning
 * learner). Each answer is the content/ answer (the source of truth); the server grades it.
 * `wrongFirst`: the first N choose / listen items get a wrong answer before the right one (M8-02
 * screenshots: skills that aren't all 100 %). `durationMs`: the lesson's minutes (default 4).
 */
export async function completeLessonViaApi(
  page: Page,
  lessonId: string,
  items: Map<string, ContentItem>,
  { wrongFirst = 0, durationMs = 240_000 }: { wrongFirst?: number; durationMs?: number } = {},
): Promise<void> {
  const csrf = (await page.context().cookies()).find((c) => c.name === "tamka_csrf")?.value;
  expect(csrf).toBeTruthy();
  const headers = { "X-CSRF-Token": csrf! };
  const lesson = (await (await page.request.get(`/api/v1/lessons/${lessonId}`)).json()) as {
    items: Array<{ id: string; revision: number; type: string; options?: string[]; pairs?: { left: Array<{ id: string; text: string }>; right: Array<{ id: string; text: string }> } }>;
    lesson_session_id: string;
  };
  for (const [n, dto] of lesson.items.entries()) {
    const { answer } = items.get(dto.id)!;
    if (n < wrongFirst && dto.type !== "match_pairs") {
      const wrong =
        dto.type === "listen_type" ? { text: "x" } : { choice: (dto.options!.indexOf(answer.options![answer.correct!]!) + 1) % dto.options!.length };
      const res = await page.request.post("/api/v1/attempts", {
        headers,
        data: { item_id: dto.id, item_revision: dto.revision, context: "lesson", answer: wrong, latency_ms: 4000 },
      });
      expect(res.ok(), await res.text()).toBe(true);
    }
    let body: unknown;
    if (dto.type === "choose_meaning" || dto.type === "choose_target") body = { choice: dto.options!.indexOf(answer.options![answer.correct!]!) };
    else if (dto.type === "listen_type") body = { text: answer.accepted![0] };
    else body = { taps: answer.pairs!.map(([l, r]) => [dto.pairs!.left.find((t) => t.text === l)!.id, dto.pairs!.right.find((t) => t.text === r)!.id]) };
    const res = await page.request.post("/api/v1/attempts", {
      headers,
      data: { item_id: dto.id, item_revision: dto.revision, context: "lesson", answer: body, latency_ms: 3000 },
    });
    expect(res.ok(), await res.text()).toBe(true);
  }
  const done = await page.request.post(`/api/v1/lessons/${lessonId}/complete`, { headers, data: { duration_ms: durationMs, lesson_session_id: lesson.lesson_session_id } });
  expect(done.ok(), await done.text()).toBe(true);
}

/** Ages a learner's cards by `days` with the dev CLI (`python -m tamka.dev.age_cards`), so their words come due. */
export function ageCards(learnerId: string, days: number): void {
  const out = execFileSync("uv", ["--directory", API_DIR, "run", "python", "-m", "tamka.dev.age_cards", learnerId, String(days)], {
    env: { ...process.env, ENV: process.env.ENV ?? "test" },
    encoding: "utf8",
  });
  expect(out).toMatch(/aged [1-9]\d* cards/);
}

/** M7-06: the item that gets a native clip in e2e (CI has no learner-facing clips otherwise). */
export const SPEAK_LESSON = "sw.u01.l02";
export const SPEAK_ITEM = "sw.u01.l02.i01"; // choose_meaning "Unaitwa nani?"

/**
 * Gives SPEAK_ITEM a native clip, recorded from Chromium's fake microphone by a consenting sw
 * reviewer through the M7-08 item recording API. Idempotent: does nothing once the item has a clip.
 */
export async function recordNativeClip(browser: Browser, testInfo: TestInfo): Promise<void> {
  const email = `e2e-speak-${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
  grantReviewer(email, "sw");
  const context = await signIn(browser, email, testInfo);
  try {
    const page = await context.newPage();
    const served = (await (await page.request.get(`/api/v1/lessons/${SPEAK_LESSON}`)).json()) as { items: Array<{ id: string; audio_url?: string | null }> };
    if (served.items.find((i) => i.id === SPEAK_ITEM)?.audio_url) return;
    await context.grantPermissions(["microphone"]);
    const csrf = (await context.cookies()).find((c) => c.name === "tamka_csrf")?.value ?? "";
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
      { item: SPEAK_ITEM, token: csrf },
    );
    expect(status).toBe(201);
  } finally {
    await context.close();
  }
}

// ───────────── M7-01: focus ─────────────

export interface FocusStop {
  /** Nothing focused (`<body>`): focus left the page (Tab past the last control) or was dropped. */
  none: boolean;
  label: string;
  /** A visible indicator: an outline of at least 2 px, or a box-shadow. */
  visible: boolean;
  /** The indicator's contrast against the background behind it, or null when it can't be measured. */
  contrast: number | null;
  /** Inside a `<main>`. */
  inMain: boolean;
  tabIndex: number;
  /** The ring's colour and the background it was measured against (for the failure message). */
  colors?: string;
}

/**
 * The focused element, whether it shows a focus indicator, and that indicator's contrast against
 * what's behind it (WCAG 1.4.11: ≥ 3:1). The outline sits outside the element, so "behind" is the
 * parent's background: semi-transparent backgrounds are composited up the tree, and a background
 * image on the way makes it unmeasurable (null).
 */
export async function focusStop(page: Page): Promise<FocusStop> {
  return page.evaluate(async () => {
    // Under prefers-reduced-motion every property transitions for 0.01 ms (globals.css sets
    // transition-duration on `*`, so transition-property is `all`): read the ring two frames after
    // the focus move, not mid-transition (it reads as the text colour then).
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    const el = document.activeElement as HTMLElement | null;
    if (!el || el === document.body || el === document.documentElement) return { none: true, label: "<body>", visible: false, contrast: null, inMain: false, tabIndex: 0 };
    const label = `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ""} "${(el.getAttribute("aria-label") ?? el.textContent ?? "").trim().replace(/\s+/g, " ").slice(0, 40)}"`;
    const inMain = !!el.closest("main");
    // Next.js dev tools (e2e runs on `next dev`); not part of the app or the production build.
    if (el.tagName.toLowerCase() === "nextjs-portal") return { none: false, label: "nextjs-portal", visible: true, contrast: null, inMain, tabIndex: 0 };
    // Computed colours are `rgb()`/`rgba()` (or `color(srgb …)`); parse those directly. A canvas
    // readback is only the fallback: on CI's GPU canvas it sometimes returned the previous pixel.
    let ctx: CanvasRenderingContext2D | null = null;
    const rgba = (color: string): [number, number, number, number] => {
      const rgb = /^rgba?\(([^)]+)\)$/.exec(color.trim());
      const srgb = /^color\(srgb ([^)]+)\)$/.exec(color.trim());
      const parts = (rgb ?? srgb)?.[1]!.split(/[\s,/]+/).filter(Boolean).map(Number);
      if (parts && parts.length >= 3 && parts.every((n) => !Number.isNaN(n))) {
        const k = rgb ? 1 : 255;
        return [parts[0]! * k, parts[1]! * k, parts[2]! * k, parts[3] ?? 1];
      }
      ctx ??= document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = "#000";
      ctx.fillStyle = color;
      ctx.fillRect(0, 0, 1, 1);
      const d = ctx.getImageData(0, 0, 1, 1).data;
      return [d[0]!, d[1]!, d[2]!, d[3]! / 255];
    };
    // A transparent input drawn by its sibling (the settings segmented control) shows its ring there.
    const drawn = parseFloat(getComputedStyle(el).opacity) === 0 && el.nextElementSibling ? (el.nextElementSibling as HTMLElement) : el;
    const s = getComputedStyle(drawn);
    const outline = s.outlineStyle !== "none" && parseFloat(s.outlineWidth) >= 2;
    const shadow = s.boxShadow !== "none" && s.boxShadow !== "";
    const ring = outline ? s.outlineColor : shadow ? (s.boxShadow.match(/rgba?\([^)]*\)/)?.[0] ?? null) : null;
    // Backgrounds from the parent up, nearest first, until an opaque one.
    const layers: Array<[number, number, number, number]> = [];
    let measurable = true;
    for (let node = drawn.parentElement; node; node = node.parentElement) {
      const cs = getComputedStyle(node);
      if (cs.backgroundImage !== "none") {
        measurable = false;
        break;
      }
      const c = rgba(cs.backgroundColor);
      if (c[3] > 0) layers.push(c);
      if (c[3] >= 1) break;
    }
    let contrast: number | null = null;
    let behind = "";
    if (ring && measurable && layers.length > 0 && layers[layers.length - 1]![3] >= 1) {
      let [r, g, b] = layers.pop()!;
      for (const [lr, lg, lb, la] of layers.reverse()) {
        r = lr * la + r * (1 - la);
        g = lg * la + g * (1 - la);
        b = lb * la + b * (1 - la);
      }
      behind = `rgb(${Math.round(r)}, ${Math.round(g)}, ${Math.round(b)})`;
      const [rr, rg, rb, ra] = rgba(ring);
      const fg = [rr * ra + r * (1 - ra), rg * ra + g * (1 - ra), rb * ra + b * (1 - ra)];
      const lum = (c: number[]) => {
        const [R, G, B] = c.map((v) => {
          const x = v / 255;
          return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * R! + 0.7152 * G! + 0.0722 * B!;
      };
      const [hi, lo] = [lum(fg), lum([r, g, b])].sort((x, y) => y - x);
      contrast = Math.round(((hi! + 0.05) / (lo! + 0.05)) * 100) / 100;
    }
    return { none: false, label, visible: outline || shadow, contrast, inMain, tabIndex: el.tabIndex, colors: `${ring} on ${behind}; outline ${s.outlineStyle} ${s.outlineWidth} ${s.outlineColor}; shadow ${s.boxShadow}; focus-visible ${el.matches(":focus-visible")}` };
  });
}

/** Problems with one focus stop: no indicator, or one under 3:1 against its background. */
export function focusProblems(stop: FocusStop): string[] {
  if (stop.none) return [];
  const out: string[] = [];
  if (!stop.visible) out.push(`no visible focus indicator on ${stop.label}`);
  if (stop.contrast !== null && stop.contrast < 3) out.push(`focus ring contrast ${stop.contrast}:1 on ${stop.label} (${stop.colors})`);
  return out;
}

/** Fails unless something has focus and shows a focus indicator of at least 3:1. */
export async function expectFocusVisible(page: Page): Promise<FocusStop> {
  const stop = await focusStop(page);
  expect(stop.none, "focus was dropped to <body>").toBe(false);
  expect(focusProblems(stop)).toEqual([]);
  return stop;
}

/** Whether `target` has focus (false if it isn't on the page). */
export async function isFocused(target: Locator): Promise<boolean> {
  return target.evaluate((el) => el === document.activeElement, undefined, { timeout: 1_000 }).catch(() => false);
}

/**
 * Presses Tab (or Shift+Tab) until `target` has focus, checking that each stop on the way shows a
 * visible focus indicator. Fails after `max` presses, so a trap or a missing control can't loop.
 */
export async function tabTo(page: Page, target: Locator, { max = 40, back = false }: { max?: number; back?: boolean } = {}): Promise<void> {
  if (await isFocused(target)) return;
  const seen: string[] = [];
  for (let i = 0; i < max; i++) {
    await page.keyboard.press(back ? "Shift+Tab" : "Tab");
    const stop = await focusStop(page);
    seen.push(stop.label);
    expect(focusProblems(stop)).toEqual([]);
    if (await isFocused(target)) return;
  }
  throw new Error(`Tab never reached the target after ${max} presses; stops: ${seen.join(" → ")}`);
}
