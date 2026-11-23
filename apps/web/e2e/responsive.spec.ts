/**
 * App shell visibility (design/SCREENS.md → Learn — home & path / Mobile home): the sidebar
 * ("App" navigation) from 768 px, the bottom tab bar ("Tabs") below it, never both.
 * The tab bar hides through one global rule in packages/ui/tamka.css (App shell).
 */
import { expect, test, type Page } from "@playwright/test";
import { enrolGuest } from "./helpers";

const VIEWPORTS = [
  { name: "1440×900 desktop", size: { width: 1440, height: 900 }, sidebar: true },
  { name: "390×844 phone", size: { width: 390, height: 844 }, sidebar: false },
] as const;

const PAGES: Array<{ path: string; needsGuest: boolean; ready: (page: Page) => Promise<void> }> = [
  {
    path: "/learn",
    needsGuest: true,
    ready: (page) => expect(page.getByRole("heading", { level: 1, name: "Your Kiswahili path" })).toBeAttached(),
  },
  {
    path: "/lexicon",
    needsGuest: false,
    ready: (page) => expect(page.getByRole("heading", { level: 1, name: "Lexicon" })).toBeVisible(),
  },
  {
    path: "/review?lang=sw",
    needsGuest: true,
    ready: (page) => expect(page.getByRole("heading", { level: 1 })).toBeAttached(),
  },
  {
    path: "/learn/unit/sw.u01/guide",
    needsGuest: false,
    ready: (page) => expect(page.getByRole("heading", { level: 1, name: "Greetings" })).toBeVisible(),
  },
];

for (const viewport of VIEWPORTS) {
  test.describe(viewport.name, () => {
    test.use({ viewport: viewport.size });

    for (const { path, needsGuest, ready } of PAGES) {
      test(`${path}: ${viewport.sidebar ? "sidebar, no tab bar" : "tab bar, no sidebar"}`, async ({ page }) => {
        if (needsGuest) await enrolGuest(page, "sw");
        await page.goto(path);
        await ready(page);
        const sidebar = page.getByRole("navigation", { name: "App", exact: true });
        const tabs = page.getByRole("navigation", { name: "Tabs", exact: true });
        if (viewport.sidebar) {
          await expect(sidebar).toBeVisible();
          await expect(tabs).toBeHidden();
        } else {
          await expect(tabs).toBeVisible();
          await expect(sidebar).toBeHidden();
          // Fixed to the bottom edge of the viewport.
          const box = await tabs.boundingBox();
          expect(box).not.toBeNull();
          expect(Math.round(box!.y + box!.height)).toBe(viewport.size.height);
        }
      });
    }
  });
}
