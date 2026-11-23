// M7-02 budget: JavaScript a route ships on first load, gzipped (docs/10 → Quality gates, item 5).
//
//   node scripts/route-js-budget.mjs            (after `next build`; the API must be running)
//
// Starts `next start` on PORT (default 3200), loads each route's HTML, collects every <script src>
// (and the rel=preload/modulepreload scripts Next adds), fetches them, gzips each at level 9 and sums
// them. Fails if the lesson route is over its budget. Prints a table, also to the GitHub job summary.
import { spawn } from "node:child_process";
import { appendFileSync } from "node:fs";
import { gzipSync } from "node:zlib";

const PORT = Number(process.env.PORT ?? 3200);
const ORIGIN = `http://localhost:${PORT}`;
const BUDGET_KB = 150;
const ROUTES = [
  { path: "/lesson/sw.u01.l01", budgetKb: BUDGET_KB },
  { path: "/", budgetKb: null },
  { path: "/learn", budgetKb: null },
];

async function waitForServer(timeoutMs = 60_000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(`${ORIGIN}/`);
      if (res.status < 500) return;
    } catch {
      // not up yet
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`next start didn't answer on ${ORIGIN} within ${timeoutMs} ms`);
}

function scriptUrls(html) {
  const urls = new Set();
  for (const m of html.matchAll(/<script[^>]*\ssrc="([^"]+)"/g)) urls.add(m[1]);
  for (const m of html.matchAll(/<link[^>]*rel="(?:preload|modulepreload)"[^>]*as="script"[^>]*href="([^"]+)"/g)) urls.add(m[1]);
  for (const m of html.matchAll(/<link[^>]*href="([^"]+)"[^>]*rel="(?:preload|modulepreload)"[^>]*as="script"/g)) urls.add(m[1]);
  return [...urls].map((u) => new URL(u.replaceAll("&amp;", "&"), ORIGIN).href);
}

async function measure(path) {
  const html = await (await fetch(`${ORIGIN}${path}`)).text();
  let raw = 0;
  let gz = 0;
  const urls = scriptUrls(html);
  for (const url of urls) {
    const body = Buffer.from(await (await fetch(url)).arrayBuffer());
    raw += body.length;
    gz += gzipSync(body, { level: 9 }).length;
  }
  return { files: urls.length, rawKb: raw / 1024, gzKb: gz / 1024 };
}

const server = spawn("pnpm", ["exec", "next", "start", "--port", String(PORT)], { stdio: "ignore", env: process.env });
let failed = false;
try {
  await waitForServer();
  const rows = [];
  for (const route of ROUTES) {
    const m = await measure(route.path);
    const over = route.budgetKb !== null && m.gzKb > route.budgetKb;
    failed ||= over;
    rows.push(
      `| ${route.path} | ${m.files} | ${m.rawKb.toFixed(1)} | ${m.gzKb.toFixed(1)} | ${route.budgetKb === null ? "–" : `${route.budgetKb}${over ? " **over**" : " ok"}`} |`,
    );
  }
  const table = [
    "### First-load JavaScript per route (production build)",
    "",
    "| Route | Scripts | Raw KB | Gzipped KB | Budget KB |",
    "| --- | --- | --- | --- | --- |",
    ...rows,
    "",
  ].join("\n");
  console.log(table);
  if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, table + "\n");
} finally {
  server.kill("SIGTERM");
}
if (failed) {
  console.error(`The lesson route ships more than ${BUDGET_KB} KB of gzipped JavaScript (M7-02).`);
  process.exit(1);
}
