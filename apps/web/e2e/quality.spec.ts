/**
 * M6-03 /quality against the real API: the numbers on the page are the API's (latest imported run,
 * KPIs, reviewer counts), smoke results carry their label, and axe passes in light and dark.
 * CI imports evals/results/*.json before e2e (an empty directory means "No eval run yet").
 */
import { expect, test } from "@playwright/test";
import { expectNoAxeViolations } from "./helpers";

interface QualityApi {
  latest: { run: { id: string } | null; results: Array<{ split: string; status: string }> };
  headline_split: string | null;
  kpis: { verified_items: number; verified_languages: number };
  reviewers: Array<{ lang: string; name: string; lead: number; regular: number }>;
}

test("the page shows the API's numbers and labels smoke results", async ({ page }) => {
  const api = (await (await page.request.get("/api/v1/quality")).json()) as QualityApi;
  await page.goto("/quality");
  await expect(page.getByRole("heading", { level: 1, name: "Model quality, in the open." })).toBeVisible();

  const kpis = page.getByRole("region", { name: "Content quality", exact: true });
  await expect(kpis).toContainText(String(api.kpis.verified_items));
  await expect(kpis).toContainText(`across ${api.kpis.verified_languages}`);

  const reviewers = page.getByRole("region", { name: "Native reviewers", exact: true });
  for (const r of api.reviewers) {
    const row = reviewers.getByRole("row", { name: new RegExp(r.name) });
    await expect(row.getByRole("cell")).toHaveText([String(r.lead), String(r.regular)]);
  }

  if (api.latest.run === null) {
    await expect(page.getByText("No eval run yet", { exact: true })).toBeVisible();
  } else {
    await expect(page.getByText(api.latest.run.id, { exact: false }).first()).toBeVisible();
    if (api.latest.results.some((r) => r.split === "smoke")) {
      await expect(page.getByRole("heading", { level: 3, name: "Harness check, not a benchmark" })).toBeVisible();
    }
    if (api.latest.results.some((r) => r.status === "unsupported")) {
      await expect(page.getByText("Not supported", { exact: true }).first()).toBeVisible();
    }
  }
  if (api.headline_split !== "clean") {
    await expect(page.getByText("Layout preview: values fill from the eval harness", { exact: true })).toBeVisible();
  }
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`axe on /quality (${colorScheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme });
    await page.goto("/quality");
    await expect(page.locator("html")).toHaveAttribute("data-theme", colorScheme);
    await expectNoAxeViolations(page);
  });
}
