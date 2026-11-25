import { mkdirSync } from "node:fs";
import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

const port = Number(process.env.PORT ?? 3000);
const apiPort = Number(process.env.API_PORT ?? 8000);
const apiOrigin = `http://127.0.0.1:${apiPort}`;
const webOrigin = `http://localhost:${port}`;
/**
 * M7-05: `DEMO=1` adds the "demo" project (e2e/demo.spec.ts, the README walkthrough recording) and
 * serves the production build (`pnpm --filter web build` first) instead of `next dev`, so the video
 * has no dev overlay and no compile pauses. Without it the demo spec never runs.
 */
const demo = !!process.env.DEMO;
/** Chromium's fake microphone (a tone), with the permission prompt auto-accepted. */
const fakeMic = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"];

/** The API writes every magic-link email here as JSON (EMAIL_OUTBOX_DIR); e2e/journey.spec.ts reads it. */
const EMAIL_OUTBOX_DIR = path.resolve(__dirname, "e2e/.outbox");
mkdirSync(EMAIL_OUTBOX_DIR, { recursive: true });
/** M8-05: sign-in codes go here as JSON (SMS_PROVIDER=console, SMS_OUTBOX_DIR); e2e/phone.spec.ts reads them. */
const SMS_OUTBOX_DIR = path.resolve(__dirname, "e2e/.sms-outbox");
mkdirSync(SMS_OUTBOX_DIR, { recursive: true });

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  // A lesson run makes ~20 API calls, and `next dev` compiles routes on first hit.
  timeout: 60_000,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL: webOrigin, trace: "retain-on-failure" },
  projects: [
    {
      name: "chromium",
      testIgnore: /demo\.spec\.ts/,
      use: {
        ...devices["Desktop Chrome"],
        // M7-08: the reviewer recorder e2e records from Chromium's fake microphone (a tone), with
        // the permission prompt auto-accepted.
        launchOptions: { args: fakeMic },
      },
    },
    ...(demo ? [{ name: "demo", testMatch: /demo\.spec\.ts/, use: { ...devices["Desktop Chrome"], launchOptions: { args: fakeMic } } }] : []),
  ],
  webServer: [
    // The lesson e2e needs the API with a migrated database and loaded content
    // (`uv run alembic upgrade head` and `uv run python -m tamka.content.load ../../content`).
    {
      command: `uv --directory ../api run uvicorn tamka.main:app --host 127.0.0.1 --port ${apiPort}`,
      url: `${apiOrigin}/health/ready`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      // Learners only ever see verified items (CLAUDE.md rule 1), whatever the local .env says.
      // Magic-link emails go to the console and the outbox dir; their links point at this web server
      // (same host as baseURL, so the session cookie set by /auth/callback is the one /learn reads).
      // With reuseExistingServer (local runs), start the API with these yourself.
      env: {
        SERVE_PENDING_CONTENT: "false",
        EMAIL_PROVIDER: "console",
        EMAIL_OUTBOX_DIR,
        // Every e2e browser signs in from 127.0.0.1; the production limit (5/h per IP) would make
        // retried runs fail on rate limiting rather than on real bugs.
        MAGIC_LINK_PER_HOUR: "100",
        // P7: the same for reviewer sign-ups (5 a day per IP in production), and the owner's
        // "new reviewer sign-up" email goes to the outbox too (e2e/reviewer-signup.spec.ts).
        REVIEWER_INTEREST_PER_DAY: "100",
        // S-01: new guest sessions and reports are limited per IP too (120 an hour, 60 a day).
        GUEST_SESSIONS_PER_HOUR: "10000",
        REPORTS_PER_DAY_PER_IP: "10000",
        REVIEWER_SIGNUP_NOTIFY: "e2e-owner@example.com",
        // M7-03: browser error reports per IP per hour (20 in production); every e2e browser
        // reports through the same proxy address.
        CLIENT_ERRORS_PER_HOUR: "1000",
        // M8-05: phone sign-in is off by default (no SMS provider). e2e turns it on with the console
        // provider, which texts nobody and writes each code to the outbox; codes per IP are raised
        // as for magic links (the per-number limits stay as in production).
        SMS_PROVIDER: "console",
        SMS_OUTBOX_DIR,
        PHONE_CODES_PER_HOUR_PER_IP: "1000",
        WEB_BASE_URL: webOrigin,
      },
    },
    // /styleguide is dev-only (404 in production builds), so e2e runs against `next dev`.
    // NEXT_PUBLIC_ENABLE_SW=1: register the service worker in dev too (production builds always
    // do), so e2e/offline.spec.ts can cache a lesson and finish it offline (M7-02). Every spec runs
    // with the worker installed, as real users do. With reuseExistingServer, start `next dev` with it.
    {
      command: demo ? `pnpm exec next start --port ${port}` : `pnpm exec next dev --port ${port}`,
      url: demo ? `${webOrigin}/` : `${webOrigin}/styleguide`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      env: { API_ORIGIN: apiOrigin, NEXT_PUBLIC_ENABLE_SW: "1" },
    },
  ],
});
