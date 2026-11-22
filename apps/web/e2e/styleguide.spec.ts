import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

for (const colorScheme of ["light", "dark"] as const) {
  test.describe(`styleguide (${colorScheme} system theme)`, () => {
    test.use({ colorScheme });

    test("follows prefers-color-scheme and has 0 axe violations", async ({ page }) => {
      await page.goto("/styleguide");
      await expect(page.locator("html")).toHaveAttribute("data-theme", colorScheme);
      await expect(page.getByRole("heading", { level: 1, name: "Styleguide" })).toBeVisible();
      // Motion is decorative; reduce it so animated elements don't race the contrast check.
      await page.emulateMedia({ reducedMotion: "reduce" });

      const results = await new AxeBuilder({ page }).analyze();
      expect(results.violations, JSON.stringify(results.violations.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target) })), null, 2)).toEqual([]);
    });
  });
}

test("theme toggle overrides the system theme and persists", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/styleguide");
  const html = page.locator("html");
  await expect(html).toHaveAttribute("data-theme", "light");

  const toggle = page.getByRole("button", { name: "Dark theme" });
  await toggle.click();
  await expect(html).toHaveAttribute("data-theme", "dark");
  await expect(toggle).toHaveAttribute("aria-pressed", "true");

  const results = await new AxeBuilder({ page }).analyze();
  expect(results.violations.map((v) => v.id)).toEqual([]);

  await page.reload();
  await expect(html).toHaveAttribute("data-theme", "dark");
});
