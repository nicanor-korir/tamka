/**
 * PR screenshots (CLAUDE.md → How to work): full-page captures of the main screens at desktop and
 * phone width, light and dark, written to apps/web/screenshots/ and uploaded by CI as the
 * `screenshots` artifact. They document a change; they don't assert pixels.
 */
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { enrolGuest } from "./helpers";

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
}

const SHOTS: Shot[] = [
  { name: "landing", url: "/", ready: (p) => expect(p.getByRole("heading", { level: 1 })).toBeVisible() },
  { name: "start", url: "/start", ready: (p) => expect(p.getByRole("heading", { level: 1 })).toBeVisible() },
  // Not the sidebar: it's hidden below 768 px (the tab bar replaces it), so role queries skip it.
  { name: "learn", url: "/learn", guest: true, ready: (p) => expect(p.locator("main").first()).toBeVisible() },
  { name: "lesson", url: "/lesson/sw.u01.l01", ready: (p) => expect(p.locator("main[data-item-id]")).toBeVisible() },
  { name: "review", url: "/review?lang=sw", guest: true, ready: (p) => expect(p.getByRole("heading", { level: 1 })).toBeVisible() },
  { name: "lexicon", url: "/lexicon", ready: (p) => expect(p.getByRole("heading", { level: 1, name: "Lexicon" })).toBeVisible() },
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
          await page.goto(shot.url);
          await shot.ready(page);
          await page.screenshot({ path: path.join(OUT, `${shot.name}-${viewport.name}-${colorScheme}.png`), fullPage: true });
        });
      }
    });
  }
}
