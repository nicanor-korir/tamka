/**
 * M7-01 accessibility audit: every page, automated (docs/10 → Accessibility audit log).
 *
 * Per page:
 * - axe with WCAG 2.0/2.1/2.2 A and AA plus best-practice rules: desktop light and dark, phone light.
 *   Critical and serious findings fail (the M7-01 AC); moderate and minor ones are written to
 *   test-results/a11y/*.json (the `a11y-report` CI artifact) for the audit log.
 * - Keyboard: the first Tab lands on "Skip to main content"; every element reached by Tab shows a
 *   visible focus indicator (outline or box-shadow).
 * - Touch targets ≥ 44 × 44 px at phone width (CLAUDE.md rule 7) for buttons, inputs and
 *   button-like links. Links inside running text are exempt (WCAG 2.5.8 inline exception).
 * - Reduced motion: with prefers-reduced-motion, nothing animates for more than 50 ms.
 * The manual screen-reader pass (VoiceOver, TalkBack) is a checklist in docs/10.
 * Admin console pages (A-01) run the same checks signed in as an admin (one sign-in per worker).
 */
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Cookie, type Page, type TestInfo } from "@playwright/test";
import { SW, completeLessonViaApi, enrolGuest, grantAdmin, signIn } from "./helpers";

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
  /** A-01: signed in as an admin. */
  admin?: boolean;
  /** Runs after goto, before the checks (e.g. open a state). */
  setup?: (page: Page) => Promise<void>;
  ready: (page: Page) => Promise<unknown>;
}

const h1 = (page: Page) => expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();

const PAGES: AuditPage[] = [
  { name: "landing", url: "/", ready: h1 },
  { name: "onboarding", url: "/start", ready: h1 },
  { name: "learn", url: "/learn", guest: true, ready: (p) => expect(p.locator("#main")).toBeVisible() },
  { name: "guidebook", url: "/learn/unit/sw.u01/guide", guest: true, ready: h1 },
  { name: "lesson", url: "/lesson/sw.u01.l01", ready: (p) => expect(p.locator("main[data-item-id]")).toBeVisible() },
  {
    name: "lesson-feedback",
    url: "/lesson/sw.u01.l01",
    ready: (p) => expect(p.locator(".tk-feedback")).toBeVisible(),
    setup: async (p) => {
      await expect(p.locator("main[data-item-id]")).toBeVisible();
      await p.keyboard.press("1");
      await p.keyboard.press("Enter");
    },
  },
  {
    name: "lesson-done",
    url: "/lesson/sw.u01.l01/done",
    ready: h1,
    setup: async () => undefined,
  },
  { name: "review-hub", url: "/review?lang=sw", guest: true, ready: h1 },
  { name: "review-session", url: "/review/session?lang=sw&mode=mixed", guest: true, ready: (p) => expect(p.locator("#main")).toBeVisible() },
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
  },
  { name: "lexicon", url: "/lexicon", ready: h1 },
  { name: "word", url: "/lexicon/sw.asante", ready: h1 },
  { name: "quality", url: "/quality", ready: h1 },
  // C-01: the privacy notice and terms (drafts), light and dark like every page here.
  { name: "privacy", url: "/privacy", ready: h1 },
  { name: "terms", url: "/terms", ready: h1 },
  { name: "save", url: "/save", ready: h1 },
  // M8-03: a guest's settings (every section but delete) and a visitor's (no session yet); the
  // signed-in page and the delete dialog are checked in light and dark in e2e/settings.spec.ts.
  { name: "settings", url: "/settings", guest: true, ready: h1 },
  { name: "settings-visitor", url: "/settings", ready: h1 },
  { name: "reviewers-join", url: "/reviewers/join?lang=ki", ready: h1 },
  { name: "reviewer-gate", url: "/reviewer", ready: h1 },
  { name: "auth-callback-error", url: "/auth/callback", ready: h1 },
  { name: "not-found", url: "/this-page-does-not-exist", ready: h1 },
  // A-01: the admin console, with the e2e database's real data.
  { name: "admin", url: "/admin", admin: true, ready: h1 },
  { name: "admin-people", url: "/admin/people", admin: true, ready: h1 },
  { name: "admin-audit", url: "/admin/audit", admin: true, ready: h1 },
  { name: "admin-reviewers", url: "/admin/reviewers", admin: true, ready: h1 },
  { name: "admin-audio", url: "/admin/audio", admin: true, ready: h1 },
  // R-13: listening tests (e2e/listening.spec.ts checks a test with pairs and a listener's page).
  { name: "admin-listening", url: "/admin/listening", admin: true, ready: h1 },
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

/** One admin sign-in per worker (sign-in links are rate limited); its cookies go to each page. */
let adminCookies: Cookie[] | null = null;
async function asAdmin(page: Page, testInfo: TestInfo): Promise<void> {
  if (adminCookies === null) {
    const email = `e2e-a11y-admin-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
    grantAdmin(email);
    const context = await signIn(page.context().browser()!, email, testInfo);
    adminCookies = await context.cookies();
    await context.close();
  }
  await page.context().addCookies(adminCookies);
}

async function open(page: Page, target: AuditPage, testInfo: TestInfo): Promise<void> {
  await page.emulateMedia({ reducedMotion: "reduce" });
  if (target.name === "lesson-done") {
    await page.addInitScript((result) => sessionStorage.setItem("tamka.lessonResult.sw.u01.l01", JSON.stringify(result)), LESSON_RESULT);
  }
  if (target.guest) await enrolGuest(page, "sw");
  if (target.admin) await asAdmin(page, testInfo);
  if (target.prepare) await target.prepare(page);
  await page.goto(target.url);
  if (target.setup) await target.setup(page);
  await target.ready(page);
}

function report(name: string, data: unknown): void {
  mkdirSync(REPORT_DIR, { recursive: true });
  writeFileSync(path.join(REPORT_DIR, `${name}.json`), JSON.stringify(data, null, 2));
}

for (const target of PAGES) {
  test.describe(`a11y: ${target.name}`, () => {
    for (const { label, viewport, colorScheme } of [
      { label: "desktop light", viewport: DESKTOP, colorScheme: "light" as const },
      { label: "desktop dark", viewport: DESKTOP, colorScheme: "dark" as const },
      { label: "phone light", viewport: PHONE, colorScheme: "light" as const },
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

    test("keyboard: skip link first, visible focus on every Tab stop", async ({ page }, testInfo) => {
      await page.setViewportSize(DESKTOP);
      await open(page, target, testInfo);
      // Start from the top of the document, as a keyboard user arriving on the page would. (Pages
      // that focus their first control on load move the Tab starting point, and blur() keeps it.)
      // Retried: a page that moves focus once it has hydrated (onboarding focuses the first card)
      // can do so between setting the start point and pressing Tab.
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
      const missing: string[] = [];
      for (let i = 0; i < 40; i++) {
        const stop = await page.evaluate(() => {
          const el = document.activeElement as HTMLElement | null;
          if (!el || el === document.body) return null;
          // Next.js dev tools (e2e runs on `next dev`); not part of the app or the production build.
          if (el.tagName.toLowerCase() === "nextjs-portal") return { visible: true, label: "nextjs-portal" };
          const s = getComputedStyle(el);
          const outline = s.outlineStyle !== "none" && parseFloat(s.outlineWidth) >= 2;
          const shadow = s.boxShadow !== "none" && s.boxShadow !== "";
          const label = `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ""} "${(el.getAttribute("aria-label") ?? el.textContent ?? "").trim().slice(0, 40)}"`;
          return { visible: outline || shadow, label };
        });
        if (stop === null) break;
        if (!stop.visible) missing.push(stop.label);
        await page.keyboard.press("Tab");
      }
      expect(missing, `no visible focus indicator on: ${missing.join(", ")}`).toEqual([]);
    });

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

    test("reduced motion: nothing keeps animating", async ({ page }, testInfo) => {
      await page.setViewportSize(DESKTOP);
      await open(page, target, testInfo);
      await page.waitForTimeout(300);
      const running = await page.evaluate(() =>
        document
          .getAnimations()
          .filter((a) => a.playState === "running" && Number(a.effect?.getComputedTiming().duration ?? 0) > 50)
          .map((a) => (a.effect as KeyframeEffect | null)?.target?.nodeName ?? "?"),
      );
      expect(running, `still animating: ${running.join(", ")}`).toEqual([]);
    });
  });
}
