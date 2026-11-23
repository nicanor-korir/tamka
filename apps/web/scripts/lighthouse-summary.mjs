// Prints the median (representative) Lighthouse run per URL from `lhci upload --target=filesystem`,
// to stdout and, in GitHub Actions, to the job summary. Usage: node scripts/lighthouse-summary.mjs
import { appendFileSync, readFileSync } from "node:fs";

const manifest = JSON.parse(readFileSync(".lighthouseci/reports/manifest.json", "utf8"));
const pct = (v) => (typeof v === "number" ? String(Math.round(v * 100)) : "–");
const rows = manifest
  .filter((run) => run.isRepresentativeRun)
  .map((run) => {
    const s = run.summary;
    return `| ${new URL(run.url).pathname} | ${pct(s.performance)} | ${pct(s.accessibility)} | ${pct(s["best-practices"])} | ${pct(s.seo)} |`;
  });
const table = [
  "### Lighthouse (mobile, median of 3, production build)",
  "",
  "| Page | Performance | Accessibility | Best practices | SEO |",
  "| --- | --- | --- | --- | --- |",
  ...rows,
  "",
].join("\n");
console.log(table);
if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, table + "\n");
