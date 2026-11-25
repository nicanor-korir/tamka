/**
 * M8-05: phone number + SMS code sign-in. In production it is off until the owner picks an SMS
 * provider; here the API runs with SMS_PROVIDER=console (playwright.config.ts), which texts nobody
 * and writes each code to e2e/.sms-outbox. Covers: /save leads with the phone, the number and code
 * steps (autocomplete="one-time-code", numeric keypad, errors announced), a guest's progress moving
 * to the new account, the masked number in /settings with its last-sign-in-method guard, and axe in
 * light and dark. Also writes the screens to apps/web/screenshots/ (save-phone-*).
 */
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { enrolGuest, expectNoAxeViolations, signIn } from "./helpers";

const SMS_OUTBOX = path.resolve(__dirname, ".sms-outbox");
const OUT = path.resolve(__dirname, "../screenshots");

/** The newest code texted to `e164` (file names start with a timestamp: name order is send order). */
function newestCode(e164: string): string | null {
  let files: string[];
  try {
    files = readdirSync(SMS_OUTBOX)
      .filter((f) => f.endsWith(".json"))
      .sort();
  } catch {
    return null;
  }
  const codes = files
    .map((f) => JSON.parse(readFileSync(path.join(SMS_OUTBOX, f), "utf8")) as { to: string; code?: string })
    .filter((m) => m.to === e164 && m.code)
    .map((m) => m.code!);
  return codes.at(-1) ?? null;
}

/** A Kenyan mobile number no other test, worker or retry uses (per-number limits are real here). */
function freshNumber(testInfo: TestInfo, salt = 0): { local: string; e164: string } {
  const n = (Date.now() * 37 + testInfo.workerIndex * 1_000 + testInfo.retry * 100 + salt) % 100_000_000;
  const eight = String(n).padStart(8, "0");
  return { local: `07${eight.slice(0, 2)} ${eight.slice(2, 5)} ${eight.slice(5)}`, e164: `+2547${eight}` };
}

async function axeLightAndDark(page: Page): Promise<void> {
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    await expectNoAxeViolations(page);
  }
}

test.describe("M8-05: phone sign-in", () => {
  test("a guest saves progress with a phone number and a texted code", async ({ page }, testInfo) => {
    await enrolGuest(page, "sw");
    await page.goto("/save");
    await expect(page.getByRole("heading", { level: 1, name: "Save your progress" })).toBeVisible();
    // The design leads with the phone; email stays one step away, on the same screen.
    await expect(page.getByLabel("Email", { exact: true })).toBeVisible();
    await axeLightAndDark(page);

    await page.getByRole("button", { name: "Continue with phone number", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Continue with your phone" })).toBeFocused();
    const number = page.getByLabel("Phone number", { exact: true });
    await expect(number).toHaveAttribute("type", "tel");
    await expect(number).toHaveAttribute("autocomplete", "tel");
    await axeLightAndDark(page);

    // A slip is caught before anything is sent, and announced.
    await number.fill("0712");
    await page.getByRole("button", { name: "Send me a code", exact: true }).click();
    await expect(page.locator("main").getByRole("alert")).toContainText("Enter your mobile number");
    await expect(number).toHaveAttribute("aria-invalid", "true");

    const phone = freshNumber(testInfo);
    await number.fill(phone.local);
    await page.getByRole("button", { name: "Send me a code", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Enter your code" })).toBeFocused();
    await expect(page.locator("main")).toContainText(`+254 7${phone.e164.slice(5, 7)} ${phone.e164.slice(7, 10)} ${phone.e164.slice(10)}`);
    const code = page.getByLabel("6-digit code", { exact: true });
    await expect(code).toHaveAttribute("autocomplete", "one-time-code");
    await expect(code).toHaveAttribute("inputmode", "numeric");
    await expect(page.getByRole("button", { name: /^Send a new code in \d:\d\d$/ })).toBeDisabled();
    await axeLightAndDark(page);

    await expect.poll(() => newestCode(phone.e164), { timeout: 10_000 }).not.toBeNull();
    const right = newestCode(phone.e164)!;
    const wrong = right === "000000" ? "111111" : "000000";
    await code.fill(wrong);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.locator("main").getByRole("alert")).toContainText("That code isn't right");
    await axeLightAndDark(page);

    await code.fill(right);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await page.waitForURL((url) => url.pathname === "/learn");

    const me = (await (await page.request.get("/api/v1/me")).json()) as {
      kind: string;
      email?: string;
      phone_masked?: string;
      enrolments: Array<{ lang: string }>;
    };
    expect(me.kind).toBe("user");
    expect(me.email).toBeUndefined();
    expect(me.phone_masked).toBe(`+254 7•• ••• ${phone.e164.slice(-3)}`);
    expect(me.enrolments.map((e) => e.lang)).toEqual(["sw"]); // the guest's course came along

    // Profile shows the number masked; it's this account's only way in, so it stays.
    await page.goto("/settings");
    const row = page.locator("[data-phone-row]");
    await expect(row).toContainText(me.phone_masked!);
    await row.getByRole("button", { name: "Remove phone number" }).click();
    await expect(page.getByText("Your phone number is how you sign in. Add an email before removing it.")).toBeVisible();
    await expect(row).toContainText(me.phone_masked!);
    await axeLightAndDark(page);
  });

  test("an account with an email adds a phone number from settings and removes it", async ({ page }, testInfo) => {
    // Sign in by email (the magic-link flow), then add a number.
    const email = `e2e-phone-${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
    const context = await signIn(page.context().browser()!, email, testInfo);
    const tab = await context.newPage();
    try {
      await tab.goto("/settings");
      await tab.getByRole("link", { name: "Add a phone number", exact: true }).click();
      await expect(tab.getByRole("heading", { level: 1, name: "Add a phone number" })).toBeFocused();
      const phone = freshNumber(testInfo, 7);
      await tab.getByLabel("Phone number", { exact: true }).fill(phone.e164);
      await tab.getByRole("button", { name: "Send me a code", exact: true }).click();
      await expect(tab.getByRole("heading", { level: 1, name: "Enter your code" })).toBeVisible();
      await expect.poll(() => newestCode(phone.e164), { timeout: 10_000 }).not.toBeNull();
      await tab.getByLabel("6-digit code", { exact: true }).fill(newestCode(phone.e164)!);
      await tab.getByRole("button", { name: "Add this number", exact: true }).click();
      await tab.waitForURL((url) => url.pathname === "/settings");
      const row = tab.locator("[data-phone-row]");
      await expect(row).toContainText(`+254 7•• ••• ${phone.e164.slice(-3)}`);

      await row.getByRole("button", { name: "Remove phone number" }).click();
      await expect(tab.getByText("Phone number removed. Sign in with your email from now on.")).toBeVisible();
      await expect(tab.getByRole("link", { name: "Add a phone number", exact: true })).toBeVisible();
    } finally {
      await context.close();
    }
  });
});

// Screens for the PR (the `screenshots` artifact): the choice, the number and the code step.
for (const colorScheme of ["light", "dark"] as const) {
  for (const viewport of [
    { name: "desktop", size: { width: 1440, height: 900 } },
    { name: "phone", size: { width: 390, height: 844 } },
  ] as const) {
    test(`screenshots: phone sign-in (${viewport.name}, ${colorScheme})`, async ({ page }, testInfo) => {
      await page.setViewportSize(viewport.size);
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await enrolGuest(page, "sw");
      await page.goto("/save");
      await expect(page.getByRole("button", { name: "Continue with phone number", exact: true })).toBeVisible();
      const shot = (step: string) => path.join(OUT, `save-phone-${step}-${viewport.name}-${colorScheme}.png`);
      await page.screenshot({ path: shot("choice"), fullPage: true });
      await page.getByRole("button", { name: "Continue with phone number", exact: true }).click();
      await expect(page.getByLabel("Phone number", { exact: true })).toBeVisible();
      await page.screenshot({ path: shot("number"), fullPage: true });
      const salt = (colorScheme === "dark" ? 2 : 1) * 10 + (viewport.name === "phone" ? 1 : 0);
      await page.getByLabel("Phone number", { exact: true }).fill(freshNumber(testInfo, salt).local);
      await page.getByRole("button", { name: "Send me a code", exact: true }).click();
      await expect(page.getByLabel("6-digit code", { exact: true })).toBeVisible();
      await page.screenshot({ path: shot("code"), fullPage: true });
    });
  }
}
