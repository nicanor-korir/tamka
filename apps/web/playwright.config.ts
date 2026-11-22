import { defineConfig, devices } from "@playwright/test";

const port = Number(process.env.PORT ?? 3000);

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL: `http://localhost:${port}`, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  // /styleguide is dev-only (404 in production builds), so e2e runs against `next dev`.
  webServer: {
    command: `pnpm exec next dev --port ${port}`,
    url: `http://localhost:${port}/styleguide`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
