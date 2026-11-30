/**
 * C-01: the privacy notice and terms are public, dated drafts, linked from the landing page's footer
 * and /settings, and axe-clean in light and dark (also in a11y.spec.ts on desktop and phone).
 */
import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations } from "./helpers";

async function axeBothThemes(page: Page) {
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    await expectNoAxeViolations(page);
  }
  await page.emulateMedia({ colorScheme: "light" });
}

test.describe("C-01 privacy and terms", () => {
  test("the landing footer opens /privacy, which links /terms", async ({ page }) => {
    await page.goto("/");
    const legal = page.getByRole("contentinfo").getByRole("navigation", { name: "Privacy and terms" });
    await legal.getByRole("link", { name: "Privacy", exact: true }).click();
    await page.waitForURL((url) => url.pathname === "/privacy");
    await expect(page.getByRole("heading", { level: 1, name: "Privacy notice" })).toBeVisible();
    await expect(page.getByText(/^Draft: last updated \d{1,2} [A-Z][a-z]+ \d{4}$/)).toBeVisible();
    await expect(page.getByRole("heading", { level: 2, name: "Your rights" })).toBeVisible();
    await expect(page.getByText(/Data Protection Act, 2019/).first()).toBeVisible();
    // After a client-side navigation Next.js streams the new <title> in; axe's document-title rule
    // must not run before it lands (M7-01: it did once in CI).
    await expect(page).toHaveTitle("Privacy notice · Tamka");
    await axeBothThemes(page);

    await page.getByRole("link", { name: "terms of use" }).click();
    await page.waitForURL((url) => url.pathname === "/terms");
    await expect(page.getByRole("heading", { level: 1, name: "Terms of use" })).toBeVisible();
    await expect(page.getByText(/^Draft: last updated /)).toBeVisible();
    await expect(page).toHaveTitle("Terms of use · Tamka");
    await axeBothThemes(page);
  });

  test("/settings links them too", async ({ page }) => {
    await page.goto("/settings");
    const legal = page.getByRole("navigation", { name: "Privacy and terms" });
    await expect(legal.getByRole("link", { name: "Privacy", exact: true })).toHaveAttribute("href", "/privacy");
    await expect(legal.getByRole("link", { name: "Terms", exact: true })).toHaveAttribute("href", "/terms");
  });

  test("both answer 200 without a session (preflight go-live checks /privacy and /terms)", async ({ request }) => {
    for (const path of ["/privacy", "/terms"]) {
      const res = await request.get(path);
      expect(res.status(), path).toBe(200);
    }
  });
});
