import { defineConfig, devices } from "@playwright/test";

const port = Number(process.env.PORT ?? 3000);
const apiPort = Number(process.env.API_PORT ?? 8000);
const apiOrigin = `http://127.0.0.1:${apiPort}`;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  // A lesson run makes ~20 API calls, and `next dev` compiles routes on first hit.
  timeout: 60_000,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL: `http://localhost:${port}`, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    // The lesson e2e needs the API with a migrated database and loaded content
    // (`uv run alembic upgrade head` and `uv run python -m tamka.content.load ../../content`).
    {
      command: `uv --directory ../api run uvicorn tamka.main:app --host 127.0.0.1 --port ${apiPort}`,
      url: `${apiOrigin}/health/ready`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      // Learners only ever see verified items (CLAUDE.md rule 1), whatever the local .env says.
      env: { SERVE_PENDING_CONTENT: "false" },
    },
    // /styleguide is dev-only (404 in production builds), so e2e runs against `next dev`.
    {
      command: `pnpm exec next dev --port ${port}`,
      url: `http://localhost:${port}/styleguide`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      env: { API_ORIGIN: apiOrigin },
    },
  ],
});
