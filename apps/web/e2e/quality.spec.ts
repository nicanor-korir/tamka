/**
 * M6-03 /quality against the real API: the numbers on the page are the API's (latest imported run,
 * KPIs, reviewer counts), smoke results carry their label, and axe passes in light and dark.
 * CI imports evals/results/*.json before e2e (an empty directory means "No eval run yet").
 */
import { expect, test } from "@playwright/test";
import { expectNoAxeViolations } from "./helpers";

interface QualityApi {
  latest: { run: { id: string } | null; results: Array<{ split: string; status: string }>; routes: unknown[] };
  headline_split: string | null;
  kpis: { verified_items: number; verified_languages: number };
  reviewers: Array<{ lang: string; name: string; lead: number; regular: number; verified_items: number }>;
  auto_check_misses: { reviewed: number } | null;
  candidate_rejection: Array<{ lang: string; name: string; decided: number; min_decided: number; rejection_rate: number | null }>;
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
    await expect(row.getByRole("cell")).toHaveText([String(r.lead), String(r.regular), String(r.verified_items)]);
  }
  // No bracket placeholders; unmeasured values say so in words.
  await expect(page.locator("main")).not.toContainText(/\[(0\.00|%|0\.0)\]/);
  await expect(kpis.getByText("Not measured yet", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Back to Tamka", exact: true })).toHaveAttribute("href", "/learn");
  if (api.latest.results.length > 0 && api.latest.routes.length === 0) {
    await expect(page.getByText(/^No model is routed yet:/)).toBeVisible();
    await expect(page.getByRole("columnheader", { name: "Router", exact: true })).toHaveCount(0);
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

  // M8-06: reviewer reasons on drafts that passed every check; null until measured on 50 drafts.
  const misses = page.getByRole("region", { name: "What the auto-checks miss", exact: true });
  if (api.auto_check_misses == null) {
    await expect(misses.getByText("Not measured yet", { exact: true })).toBeVisible();
    await expect(misses.getByRole("table")).toHaveCount(0);
  } else {
    await expect(misses).toContainText(`Of ${api.auto_check_misses.reviewed} reviewed drafts`);
  }

  // P3: the AI candidate-word rejected-or-corrected rate per language, "Not measured yet" below 50 decided.
  const candidates = page.getByRole("region", { name: "AI-proposed words", exact: true });
  expect(api.candidate_rejection.map((r) => r.lang).slice(0, 2)).toEqual(["sw", "kln-nandi"]);
  for (const r of api.candidate_rejection) {
    const row = candidates.getByRole("row", { name: new RegExp(r.name) });
    if (r.rejection_rate === null) {
      await expect(row.getByRole("cell")).toHaveText([`${r.decided} of ${r.min_decided}`, "–", "–", "Not measured yet"]);
    } else {
      await expect(row.getByRole("cell").first()).toHaveText(String(r.decided));
    }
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
