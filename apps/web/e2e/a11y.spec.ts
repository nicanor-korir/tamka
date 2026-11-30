/**
 * M7-01 accessibility audit: every page, automated (docs/10 → Accessibility audit;
 * docs/accessibility/2026-11-25-audit.md). The keyboard journeys are in a11y-keyboard.spec.ts.
 *
 * Per page or state:
 * - axe with WCAG 2.0/2.1/2.2 A and AA plus best-practice rules, desktop and phone, light and dark.
 *   Critical and serious findings fail (the M7-01 AC); moderate and minor ones are written to
 *   test-results/a11y/*.json (the `a11y-report` CI artifact) for the audit log.
 * - Keyboard (light and dark): the first Tab lands on "Skip to main content"; every Tab stop shows a
 *   visible focus indicator with at least 3:1 contrast against what's behind it; Tab order follows
 *   the DOM (no positive tabindex); Tab eventually leaves the page (no focus trap).
 * - Structure: one `main`, one h1, no skipped heading levels, and the skip link moves the Tab
 *   start into `main`.
 * - Touch targets ≥ 44 × 44 px at phone width (CLAUDE.md rule 7) for buttons, inputs and
 *   button-like links. Links inside running text are exempt (WCAG 2.5.8 inline exception).
 * - Reduced motion: with prefers-reduced-motion, no CSS animation or transition is longer than
 *   0.01 s (computed on every element), and nothing is still animating.
 * - Language: on learner pages, Kiswahili, Gĩkũyũ and Nandi words from content/ sit inside a
 *   matching `lang` attribute (screen readers switch voice).
 * The manual screen-reader pass (VoiceOver, TalkBack) is the owner's: the script is in docs/10.
 * Staff pages (admin console, reviewer desk) run signed in as one admin who also leads Kiswahili
 * (one sign-in per worker).
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Cookie, type Page, type TestInfo } from "@playwright/test";
import { SW, ageCards, answerByKeyboard, completeLessonViaApi, current, enrolGuest, focusProblems, focusStop, grantAdmin, grantReviewer, signIn } from "./helpers";

const REPORT_DIR = path.resolve(__dirname, "../test-results/a11y");
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];
const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };

interface AuditPage {
  name: string;
  url: string;
  guest?: boolean;
  /** Runs after enrolling the guest, before goto (e.g. finish a lesson for real-looking data). */
  prepare?: (page: Page) => Promise<void>;
  /** Signed in as an admin who also leads Kiswahili reviews (admin console, reviewer desk, settings). */
  staff?: boolean;
  /** R-11: signed in as an admin who has given voice consent with credit (the studio import panel's ready state). */
  studio?: boolean;
  /** Runs after goto, before the checks (e.g. open a state). */
  setup?: (page: Page) => Promise<void>;
  ready: (page: Page) => Promise<unknown>;
  /** A modal state: the page behind is inert, so the page-level keyboard and structure checks don't apply (a11y-keyboard.spec.ts covers its keys). */
  modal?: boolean;
  /** Check that target-language words carry `lang` (learner pages). */
  langCheck?: boolean;
}

const h1 = (page: Page) => expect(page.getByRole("heading", { level: 1 }).first()).toBeAttached();

/** Answers the lesson by keyboard until an item of `type` shows. */
const until = (type: string) => async (page: Page) => {
  await expect(page.locator("main[data-item-id]")).toBeVisible();
  for (let i = 0; i < 9 && (await current(page)).type !== type; i++) await answerByKeyboard(page, SW);
  expect((await current(page)).type).toBe(type);
};

/** A guest who finished lesson 1 a month ago: words are due (real review data). */
const wordsDue = async (page: Page) => {
  await completeLessonViaApi(page, "sw.u01.l01", SW, { wrongFirst: 2 });
  const me = (await (await page.request.get("/api/v1/me")).json()) as { id: string };
  ageCards(me.id, 30);
};

/** A pending reviewer application for Kiswahili, so /reviewer/applications has a card. */
const application = async (page: Page) => {
  const csrf = (await page.context().cookies()).find((c) => c.name === "tamka_csrf")?.value ?? "";
  const res = await page.request.post("/api/v1/reviewer-interest", {
    headers: { "X-CSRF-Token": csrf },
    data: { email: `e2e-a11y-applicant-${Date.now()}@example.com`, lang: "sw", proficiency: "native", dialect: "Mombasa", note: "I teach Kiswahili.", can_record: true, consent: true },
  });
  expect(res.status(), await res.text()).toBe(204);
};

const PAGES: AuditPage[] = [
  { name: "landing", url: "/", ready: h1, langCheck: true },
  { name: "onboarding", url: "/start", ready: h1, langCheck: true },
  { name: "learn", url: "/learn", guest: true, ready: (p) => expect(p.locator("#main")).toBeVisible(), langCheck: true },
  { name: "guidebook", url: "/learn/unit/sw.u01/guide", guest: true, ready: h1, langCheck: true },
  { name: "lesson", url: "/lesson/sw.u01.l01", ready: (p) => expect(p.locator("main[data-item-id]")).toBeVisible(), langCheck: true },
  {
    name: "lesson-feedback",
    url: "/lesson/sw.u01.l01",
    ready: (p) => expect(p.locator(".tk-feedback")).toBeVisible(),
    setup: async (p) => {
      await expect(p.locator("main[data-item-id]")).toBeVisible();
      await p.keyboard.press("1");
      await p.keyboard.press("Enter");
    },
    langCheck: true,
  },
  { name: "lesson-listening", url: "/lesson/sw.u01.l01", setup: until("listen_type"), ready: (p) => expect(p.getByLabel("Your answer", { exact: true })).toBeVisible() },
  { name: "lesson-match-pairs", url: "/lesson/sw.u01.l01", setup: until("match_pairs"), ready: (p) => expect(p.locator('[data-side="left"]').first()).toBeVisible(), langCheck: true },
  { name: "lesson-done", url: "/lesson/sw.u01.l01/done", ready: h1, langCheck: true },
  { name: "review-hub", url: "/review?lang=sw", guest: true, ready: h1 },
  { name: "review-hub-due", url: "/review?lang=sw", guest: true, prepare: wordsDue, ready: (p) => expect(p.getByRole("figure")).toBeVisible(), langCheck: true },
  { name: "review-session", url: "/review/session?lang=sw&mode=mixed", guest: true, ready: (p) => expect(p.getByRole("heading", { level: 1, name: "Nothing to review right now" })).toBeVisible() },
  { name: "review-session-due", url: "/review/session?lang=sw&mode=mixed", guest: true, prepare: wordsDue, ready: (p) => expect(p.locator("main[data-item-id]")).toBeVisible() },
  // M8-02: brand-new, and after two lessons with a few wrong answers (dark-mode contrast on data).
  { name: "progress", url: "/progress?lang=sw", guest: true, ready: h1 },
  {
    name: "progress-returning",
    url: "/progress?lang=sw",
    guest: true,
    prepare: async (p) => {
      await completeLessonViaApi(p, "sw.u01.l01", SW, { wrongFirst: 3, durationMs: 360_000 });
      await completeLessonViaApi(p, "sw.u01.l02", SW, { wrongFirst: 1 });
    },
    ready: (p) => expect(p.getByRole("table", { name: /Your Kiswahili words/ })).toBeVisible(),
    langCheck: true,
  },
  { name: "lexicon", url: "/lexicon", ready: h1, langCheck: true },
  { name: "word", url: "/lexicon/sw.asante", ready: h1, langCheck: true },
  { name: "quality", url: "/quality", ready: h1 },
  // C-01: the privacy notice and terms (drafts).
  { name: "privacy", url: "/privacy", ready: h1 },
  { name: "terms", url: "/terms", ready: h1 },
  { name: "save", url: "/save", ready: h1 },
  // M8-03: a guest's settings, a visitor's (no session yet), a signed-in account's, and its delete
  // dialog. The restore offer (after a real deletion) is checked in light and dark in settings.spec.ts.
  { name: "settings", url: "/settings", guest: true, ready: h1 },
  { name: "settings-visitor", url: "/settings", ready: h1 },
  { name: "settings-account", url: "/settings", staff: true, ready: (p) => expect(p.getByRole("button", { name: "Delete…" })).toBeVisible() },
  {
    name: "settings-delete-dialog",
    url: "/settings",
    staff: true,
    modal: true,
    setup: async (p) => {
      await p.getByRole("button", { name: "Delete…" }).click();
    },
    ready: (p) => expect(p.getByRole("alertdialog", { name: "Delete your account?" })).toBeVisible(),
  },
  { name: "reviewers-join", url: "/reviewers/join?lang=ki", ready: h1 },
  { name: "reviewer-gate", url: "/reviewer", ready: h1 },
  { name: "auth-callback-error", url: "/auth/callback", ready: h1 },
  { name: "not-found", url: "/this-page-does-not-exist", ready: h1 },
  // The reviewer desk and its pages (R-10, P7, M7-07, M7-08), with the e2e database's real queue.
  { name: "reviewer-desk", url: "/reviewer?lang=sw", staff: true, ready: (p) => expect(p.locator("#queue-title")).toBeVisible() },
  { name: "reviewer-words", url: "/reviewer/words?lang=sw", staff: true, ready: (p) => expect(p.getByRole("heading", { level: 1, name: "Word review" })).toBeAttached() },
  { name: "reviewer-applications", url: "/reviewer/applications?lang=sw", staff: true, prepare: application, ready: (p) => expect(p.locator("article[data-application-id]").first()).toBeVisible() },
  { name: "reviewer-audio", url: "/reviewer/audio?lang=sw", staff: true, ready: h1 },
  { name: "reviewer-suggest", url: "/reviewer/suggest?lang=sw", staff: true, ready: h1 },
  // R-14: lead lesson sign-off (the staff account leads Kiswahili). Viewing decides nothing.
  { name: "reviewer-lessons", url: "/reviewer/lessons?lang=sw", staff: true, ready: h1 },
  { name: "reviewer-lesson-signoff", url: "/reviewer/lessons/sw.u02.l02", staff: true, ready: (p) => expect(p.getByRole("article").first()).toBeVisible() },
  // A-01: the admin console, with the e2e database's real data.
  { name: "admin", url: "/admin", staff: true, ready: h1 },
  { name: "admin-people", url: "/admin/people", staff: true, ready: h1 },
  { name: "admin-audit", url: "/admin/audit", staff: true, ready: h1 },
  { name: "admin-reviewers", url: "/admin/reviewers", staff: true, ready: h1 },
  // R-11: the studio import panel, before voice consent (and its consent dialog) and ready to import.
  { name: "admin-audio", url: "/admin/audio", staff: true, ready: (p) => expect(p.getByRole("region", { name: "Import studio recordings" })).toContainText("Give your voice consent first") },
  {
    name: "admin-audio-studio-consent",
    url: "/admin/audio",
    staff: true,
    modal: true,
    setup: async (p) => {
      await p.getByRole("region", { name: "Import studio recordings" }).getByRole("button", { name: "Give voice consent" }).click();
    },
    ready: (p) => expect(p.getByRole("dialog", { name: "Lend your voice to Tamka" })).toBeVisible(),
  },
  { name: "admin-audio-studio-ready", url: "/admin/audio", studio: true, ready: (p) => expect(p.getByRole("region", { name: "Import studio recordings" }).getByLabel(/Studio zip/)).toBeVisible() },
  { name: "admin-usage", url: "/admin/usage", staff: true, ready: h1 },
  { name: "admin-errors", url: "/admin/errors", staff: true, ready: h1 },
  // R-13: listening tests (e2e/listening.spec.ts checks a test with pairs and a listener's page).
  { name: "admin-listening", url: "/admin/listening", staff: true, ready: h1 },
  { name: "listen-expired", url: "/listen/not-a-valid-invite-token-at-all-xxxxxxxxxx", ready: h1 },
];

const LESSON_RESULT = {
  lessonId: "sw.u01.l01",
  lang: "sw",
  title: "Saying hello",
  result: {
    xp: 24,
    accuracy: 0.92,
    duration_ms: 340000,
    new_words: [
      { lexeme: { id: "sw.asante", text: "Asante", gloss_en: "thank you" }, next_review_at: "2026-12-01T09:00:00Z" },
      { lexeme: { id: "sw.habari_yako", text: "Habari yako?", gloss_en: "How are you? (lit. your news?)" }, next_review_at: "2026-11-30T09:00:00Z" },
    ],
    streak: null,
  },
};

/**
 * One sign-in per worker and kind (sign-in links are rate limited); its cookies go to each page.
 * "staff": an admin who leads Kiswahili. "studio": an admin and Kiswahili reviewer who has given
 * voice consent with credit (R-11), kept apart so the staff account's studio panel stays at consent.
 */
const sessions = new Map<"staff" | "studio", Cookie[]>();
async function asStaff(page: Page, testInfo: TestInfo, kind: "staff" | "studio" = "staff"): Promise<void> {
  if (!sessions.has(kind)) {
    const email = `e2e-a11y-${kind}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
    grantAdmin(email);
    grantReviewer(email, "sw", { lead: kind === "staff" });
    const context = await signIn(page.context().browser()!, email, testInfo);
    if (kind === "studio") {
      const csrf = (await context.cookies()).find((c) => c.name === "tamka_csrf")?.value ?? "";
      const res = await context.request.post("/api/v1/reviewer/voice-consent", {
        headers: { "X-CSRF-Token": csrf },
        data: { adult: true, training: true, credit: true, credit_name: "E2E Speaker" },
      });
      expect(res.ok(), await res.text()).toBe(true);
    }
    sessions.set(kind, await context.cookies());
    await context.close();
  }
  await page.context().addCookies(sessions.get(kind)!);
}

async function open(page: Page, target: AuditPage, testInfo: TestInfo): Promise<void> {
  await page.emulateMedia({ reducedMotion: "reduce" });
  if (target.name === "lesson-done") {
    await page.addInitScript((result) => sessionStorage.setItem("tamka.lessonResult.sw.u01.l01", JSON.stringify(result)), LESSON_RESULT);
  }
  if (target.guest) await enrolGuest(page, "sw");
  if (target.staff) await asStaff(page, testInfo);
  if (target.studio) await asStaff(page, testInfo, "studio");
  if (target.prepare) await target.prepare(page);
  await page.goto(target.url);
  if (target.setup) await target.setup(page);
  await target.ready(page);
}

function report(name: string, data: unknown): void {
  mkdirSync(REPORT_DIR, { recursive: true });
  writeFileSync(path.join(REPORT_DIR, `${name}.json`), JSON.stringify(data, null, 2));
}

/** Moves the Tab start to the top of the document, as a keyboard user arriving on the page. */
async function fromTop(page: Page): Promise<void> {
  // Pages that focus their first control on load move the Tab start, and blur() keeps it. Retried:
  // a page that moves focus once it has hydrated (onboarding focuses its heading) can do so between
  // setting the start point and pressing Tab.
  await expect(async () => {
    await page.evaluate(() => {
      const start = document.createElement("div");
      start.tabIndex = -1;
      document.body.prepend(start);
      start.focus();
      start.addEventListener("blur", () => start.remove(), { once: true });
    });
    await page.keyboard.press("Tab");
    await expect(page.locator(":focus")).toHaveText("Skip to main content", { timeout: 1_000 });
  }).toPass({ timeout: 15_000 });
}

/**
 * Kiswahili, Gĩkũyũ and Nandi texts from content/ (lesson prompts and verified lexicon words),
 * mapped to their BCP 47 tag. A text found in two languages is left out.
 */
function targetTexts(): Record<string, string> {
  const content = path.resolve(__dirname, "../../../content");
  const tag: Record<string, string> = { sw: "sw", ki: "ki", "kln-nandi": "kln" };
  const seen = new Map<string, string | null>();
  const add = (text: string, lang: string) => {
    const t = text.normalize("NFC").trim();
    if (t.length < 3) return;
    seen.set(t, seen.has(t) && seen.get(t) !== lang ? null : lang);
  };
  for (const lang of Object.keys(tag)) {
    for (const line of readFileSync(path.join(content, "lexicon", `${lang}.jsonl`), "utf8").split("\n")) {
      if (!line.trim()) continue;
      const w = JSON.parse(line) as { text: string; trust: string };
      if (w.trust === "verified") add(w.text, tag[lang]!);
    }
  }
  for (const item of SW.values()) {
    const prompt = (item as unknown as { prompt?: { text?: string } }).prompt;
    if (item.type === "choose_meaning" && prompt?.text) add(prompt.text, "sw");
  }
  return Object.fromEntries([...seen].filter((e): e is [string, string] => e[1] !== null));
}

for (const target of PAGES) {
  test.describe(`a11y: ${target.name}`, () => {
    for (const { label, viewport, colorScheme } of [
      { label: "desktop light", viewport: DESKTOP, colorScheme: "light" as const },
      { label: "desktop dark", viewport: DESKTOP, colorScheme: "dark" as const },
      { label: "phone light", viewport: PHONE, colorScheme: "light" as const },
      { label: "phone dark", viewport: PHONE, colorScheme: "dark" as const },
    ]) {
      test(`axe (${label})`, async ({ page }, testInfo) => {
        await page.setViewportSize(viewport);
        await page.emulateMedia({ colorScheme });
        await open(page, target, testInfo);
        const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
        const findings = results.violations.map((v) => ({ id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.map((n) => n.target.join(" ")) }));
        report(`${target.name}-${label.replace(" ", "-")}`, { url: target.url, findings, passes: results.passes.length });
        const blocking = findings.filter((f) => f.impact === "critical" || f.impact === "serious");
        expect(blocking, JSON.stringify(blocking, null, 2)).toEqual([]);
      });
    }

    if (!target.modal) {
      for (const colorScheme of ["light", "dark"] as const) {
        test(`keyboard (${colorScheme}): skip link first, visible focus with 3:1 contrast, DOM order, no trap`, async ({ page }, testInfo) => {
          await page.setViewportSize(DESKTOP);
          await page.emulateMedia({ colorScheme });
          await open(page, target, testInfo);
          await fromTop(page);
          const problems: string[] = [];
          const positive = await page.evaluate(() => Array.from(document.querySelectorAll<HTMLElement>("[tabindex]")).filter((el) => el.tabIndex > 0).map((el) => el.outerHTML.slice(0, 80)));
          problems.push(...positive.map((p) => `positive tabindex: ${p}`));
          let left = false;
          for (let i = 0; i < 250; i++) {
            const stop = await focusStop(page);
            if (stop.none) {
              left = true;
              break;
            }
            problems.push(...focusProblems(stop));
            // Tab order follows the DOM: each stop comes after the one before (dialogs aren't open here).
            const ordered = await page.evaluate(() => {
              const w = window as unknown as { __a11yPrev?: Element };
              const el = document.activeElement!;
              const prev = w.__a11yPrev;
              w.__a11yPrev = el;
              return !prev || !prev.isConnected || prev === el || !!(prev.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING);
            });
            if (!ordered) problems.push(`out of DOM order: ${stop.label}`);
            await page.keyboard.press("Tab");
          }
          expect(problems, problems.join("\n")).toEqual([]);
          // Tab past the last control leaves the page: nothing traps focus.
          expect(left, "Tab never left the page (a focus trap, or more than 250 stops)").toBe(true);
        });
      }

      test("structure: one main, one h1, no skipped heading levels, a working skip link", async ({ page }, testInfo) => {
        await page.setViewportSize(DESKTOP);
        await open(page, target, testInfo);
        const outline = await page.evaluate(() => {
          const shown = (el: Element) => !el.closest('[aria-hidden="true"], [hidden]') && getComputedStyle(el).display !== "none";
          const mains = Array.from(document.querySelectorAll('main, [role="main"]')).filter(shown).length;
          const headings = Array.from(document.querySelectorAll("h1, h2, h3, h4, h5, h6"))
            .filter(shown)
            .map((h) => ({ level: Number(h.tagName[1]), text: (h.textContent ?? "").trim().slice(0, 50) }));
          return { mains, headings };
        });
        expect(outline.mains, "main landmarks").toBe(1);
        expect(outline.headings.filter((h) => h.level === 1).map((h) => h.text), "h1s").toHaveLength(1);
        const skips: string[] = [];
        outline.headings.reduce((prev, h) => {
          if (h.level > prev + 1) skips.push(`h${prev} → h${h.level} "${h.text}"`);
          return h.level;
        }, 1);
        expect(skips, "skipped heading levels").toEqual([]);

        // The skip link: Enter on it, then Tab lands inside main (if main has anything to focus).
        await fromTop(page);
        await page.keyboard.press("Enter");
        const focusable = await page.locator("main").evaluate(
          (main) => main.querySelectorAll('a[href], button:enabled, input:enabled:not([type="hidden"]), select:enabled, textarea:enabled, summary, [tabindex]:not([tabindex="-1"])').length,
        );
        if (focusable > 0) {
          await page.keyboard.press("Tab");
          expect((await focusStop(page)).inMain, "Tab after the skip link lands in main").toBe(true);
        }
      });
    }

    test("touch targets ≥ 44 px (phone)", async ({ page }, testInfo) => {
      await page.setViewportSize(PHONE);
      await open(page, target, testInfo);
      const small = await page.evaluate(() => {
        // Controls only: decorative chips (a .tk-lang <span>) aren't targets.
        const selector =
          'button, [role="button"], select, textarea, summary, input:not([type="hidden"]):not([type="radio"]):not([type="checkbox"]), a.tk-btn, a.tk-tab, a.tk-lang, a.tk-node, button.tk-lang';
        const px = (v: string) => (v.endsWith("px") ? parseFloat(v) : 0);
        const out: string[] = [];
        for (const el of Array.from(document.querySelectorAll<HTMLElement>(selector))) {
          const box = el.getBoundingClientRect();
          // A control may extend its hit area with an absolutely positioned ::after (e.g. the 28 px
          // trust badge pill has an invisible 44 px target): count that area.
          const after = getComputedStyle(el, "::after");
          const extends_ = after.content !== "none" && after.position === "absolute";
          const r = {
            width: box.width + (extends_ ? Math.max(0, -px(after.left)) + Math.max(0, -px(after.right)) : 0),
            height: box.height + (extends_ ? Math.max(0, -px(after.top)) + Math.max(0, -px(after.bottom)) : 0),
          };
          const style = getComputedStyle(el);
          if (box.width === 0 || box.height === 0 || style.visibility === "hidden" || el.closest('[aria-hidden="true"]')) continue;
          if (el.closest(".visually-hidden") || el.classList.contains("skip-link")) continue;
          if (r.width < 44 || r.height < 44) {
            out.push(`${el.tagName.toLowerCase()} "${(el.getAttribute("aria-label") ?? el.textContent ?? "").trim().slice(0, 30)}" ${Math.round(r.width)}×${Math.round(r.height)}`);
          }
        }
        return out;
      });
      expect(small, small.join("\n")).toEqual([]);
    });

    test("reduced motion: no animation or transition over 0.01 s", async ({ page }, testInfo) => {
      await page.setViewportSize(DESKTOP);
      await open(page, target, testInfo);
      await page.waitForTimeout(300);
      const slow = await page.evaluate(() => {
        const seconds = (list: string) => Math.max(0, ...list.split(",").map((v) => (v.trim().endsWith("ms") ? parseFloat(v) / 1000 : parseFloat(v))));
        const out: string[] = [];
        for (const el of Array.from(document.querySelectorAll("*"))) {
          if (el.closest("nextjs-portal")) continue;
          for (const pseudo of [null, "::before", "::after"]) {
            const s = getComputedStyle(el, pseudo);
            const name = `${el.tagName.toLowerCase()}${el.className && typeof el.className === "string" ? `.${el.className.split(" ")[0]}` : ""}${pseudo ?? ""}`;
            if (s.animationName !== "none" && seconds(s.animationDuration) > 0.01) out.push(`animation ${s.animationName} ${s.animationDuration} on ${name}`);
            if (seconds(s.transitionDuration) > 0.01) out.push(`transition ${s.transitionProperty} ${s.transitionDuration} on ${name}`);
          }
        }
        // Script-driven animations (Web Animations API) aren't touched by the CSS rule.
        for (const a of document.getAnimations()) {
          if (a.playState === "running" && Number(a.effect?.getComputedTiming().duration ?? 0) > 10) {
            out.push(`running ${(a.effect as KeyframeEffect | null)?.target?.nodeName ?? "?"}`);
          }
        }
        return out;
      });
      expect(slow, slow.join("\n")).toEqual([]);
    });

    if (target.langCheck) {
      test("lang: target-language words carry a matching lang attribute", async ({ page }, testInfo) => {
        await page.setViewportSize(DESKTOP);
        await open(page, target, testInfo);
        const texts = targetTexts();
        const result = await page.evaluate((known) => {
          const found: string[] = [];
          const wrong: string[] = [];
          const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
          for (let node = walker.nextNode(); node; node = walker.nextNode()) {
            const parent = node.parentElement;
            if (!parent || parent.closest("script, style, [aria-hidden='true'], nextjs-portal")) continue;
            // “Habari” in quotes or with a trailing colon still counts.
            const text = (node.textContent ?? "").normalize("NFC").trim().replace(/^[“"]|[”":]$/g, "").trim();
            const want = known[text];
            if (!want) continue;
            found.push(text);
            const lang = parent.closest("[lang]")?.getAttribute("lang") ?? "";
            if (lang !== want && !lang.startsWith(`${want}-`)) wrong.push(`“${text}” in lang="${lang}" (want ${want}) at <${parent.tagName.toLowerCase()} class="${parent.className}">`);
          }
          return { found, wrong };
        }, texts);
        expect(result.wrong, result.wrong.join("\n")).toEqual([]);
        testInfo.annotations.push({ type: "target-language texts checked", description: String(result.found.length) });
      });
    }
  });
}
