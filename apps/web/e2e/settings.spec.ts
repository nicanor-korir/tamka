/**
 * M8-03 Profile and settings (/settings): the settings reach the server (strict tildes changes
 * server-side grading), "Download my data" holds only the learner's own data, "Delete my account"
 * ends every session and frees the email, the theme persists without a flash, the mic test
 * uploads nothing, and the page is axe-clean in light and dark (the delete dialog too).
 * Screenshots: settings-user-*, settings-delete-*.
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { approveLesson, completeLessonViaApi, enrolGuest, expectNoAxeViolations, grantReviewer, signIn, SW } from "./helpers";

const OUT = path.resolve(__dirname, "../screenshots");

const csrf = async (page: Page): Promise<string> => {
  const value = (await page.context().cookies()).find((c) => c.name === "tamka_csrf")?.value;
  expect(value).toBeTruthy();
  return value!;
};

/** A fresh address per run: deleted accounts and exports shouldn't leak between retries. */
const unique = (name: string) => `e2e-${name}-${Date.now().toString(36)}-${Math.floor(Math.random() * 1e6)}@example.com`;

async function saved(page: Page, text: string): Promise<void> {
  await expect(page.locator("[data-settings-status]")).toHaveText(text);
}

test.describe("settings", () => {
  test("strict tildes reaches server-side grading", async ({ page, browser }, testInfo) => {
    // Gĩkũyũ is pending since the trust audit: a lead approves ki.u01.l01 in this e2e database.
    await approveLesson(browser, testInfo, "ki", "ki.u01.l01");
    await enrolGuest(page, "sw");
    const lesson = (await (await page.request.get("/api/v1/lessons/ki.u01.l01")).json()) as {
      items: Array<{ id: string; revision: number; type: string }>;
    };
    const item = lesson.items.find((i) => i.id === "ki.u01.l01.i05");
    expect(item, "ki.u01.l01.i05 (Wĩ mwega?) is served").toBeTruthy();
    const answer = async (text: string) => {
      const res = await page.request.post("/api/v1/attempts", {
        headers: { "X-CSRF-Token": await csrf(page) },
        data: { item_id: item!.id, item_revision: item!.revision, context: "lesson", answer: { text }, latency_ms: 4000 },
      });
      expect(res.ok(), await res.text()).toBe(true);
      return ((await res.json()) as { verdict: string }).verdict;
    };
    // Default: tolerant (CLAUDE.md rule 4).
    expect(await answer("Wi mwega?")).toBe("almost");

    await page.goto("/settings");
    await expect(page.getByRole("heading", { level: 1, name: "Profile and settings" })).toBeVisible();
    await expect(page.getByText("You're learning as a guest")).toBeVisible();
    const strict = page.getByRole("switch", { name: /Strict tildes/ });
    await expect(strict).not.toBeChecked();
    await strict.check();
    await saved(page, "Strict tildes on. Saved.");
    // The server grades with the learner's setting, not the client's say-so (rule 8).
    expect(await answer("Wi mwega?")).toBe("incorrect");
    expect(await answer("Wĩ mwega?")).toBe("correct");

    await page.reload();
    await expect(page.getByRole("switch", { name: /Strict tildes/ })).toBeChecked();
  });

  test("download my data: the learner's own rows only", async ({ browser }, testInfo) => {
    const a = unique("export-a");
    const b = unique("export-b");
    const ctxB = await signIn(browser, b, testInfo);
    const pageB = await ctxB.newPage();
    await enrolViaApi(pageB);
    await completeLessonViaApi(pageB, "sw.u01.l01", SW);
    const idB = ((await (await pageB.request.get("/api/v1/me")).json()) as { id: string }).id;
    await ctxB.close();

    const ctxA = await signIn(browser, a, testInfo);
    const page = await ctxA.newPage();
    await enrolViaApi(page);
    await completeLessonViaApi(page, "sw.u01.l01", SW);
    await page.goto("/settings");
    await expect(page.getByText(a, { exact: true }).first()).toBeVisible();
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: /Download/ }).click()]);
    expect(download.suggestedFilename()).toMatch(/^tamka-data-\d{4}-\d{2}-\d{2}\.json$/);
    const raw = readFileSync((await download.path())!, "utf8");
    const data = JSON.parse(raw) as { account: { email: string; kind: string }; attempts: unknown[]; cards: unknown[]; enrolments: Array<{ lang: string }> };
    expect(data.account).toMatchObject({ kind: "user", email: a });
    expect(data.attempts.length).toBeGreaterThan(0);
    expect(data.cards.length).toBeGreaterThan(0);
    expect(data.enrolments.map((e) => e.lang)).toEqual(["sw"]);
    expect(raw).not.toContain(b);
    expect(raw).not.toContain(idB);
    await expect(page.getByText("Your data is downloading.")).toBeVisible();
    await ctxA.close();
  });

  test("delete my account: the session is gone and the email can sign up fresh", async ({ browser }, testInfo) => {
    const email = unique("delete");
    grantReviewer(email, "sw"); // review roles go too; the decisions would stay without the name
    const ctx = await signIn(browser, email, testInfo);
    const page = await ctx.newPage();
    await enrolViaApi(page);
    await completeLessonViaApi(page, "sw.u01.l01", SW);
    const before = ((await (await page.request.get("/api/v1/me")).json()) as { id: string }).id;

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/settings");
    await expect(page.getByText("Kiswahili reviewer")).toBeVisible();
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await expectNoAxeViolations(page);
      await page.screenshot({ path: path.join(OUT, `settings-user-desktop-${colorScheme}.png`), fullPage: true });
    }

    const open = page.getByRole("button", { name: "Delete…" });
    await open.click();
    const dialog = page.getByRole("alertdialog", { name: "Delete your account?" });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Keep my account" })).toBeFocused();
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await expectNoAxeViolations(page, "[role=alertdialog]");
      await page.screenshot({ path: path.join(OUT, `settings-delete-desktop-${colorScheme}.png`) });
    }
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(open).toBeFocused();

    await open.click();
    const confirm = dialog.getByRole("button", { name: "Delete my account" });
    await expect(confirm).toBeDisabled();
    await dialog.getByLabel("Type “delete” to confirm").fill("delete");
    await confirm.click();
    await page.waitForURL("**/settings?deleted=1");
    await expect(page.getByText("Your account was deleted.")).toBeVisible();
    await expect(page.getByText("You haven't started yet")).toBeVisible();

    // Every session of the account is gone: this browser's (cookie cleared) and any copy of it.
    expect((await page.request.get("/api/v1/me")).status()).toBe(401);
    await ctx.close();

    // The same email signs up again: a new, empty account.
    const again = await signIn(browser, email, testInfo);
    const fresh = await again.newPage();
    const me = (await (await fresh.request.get("/api/v1/me")).json()) as { id: string; enrolments: unknown[]; roles: string[] };
    expect(me.id).not.toBe(before);
    expect(me.enrolments).toEqual([]);
    expect(me.roles).toEqual(["learner"]);
    await again.close();
  });

  test("theme and reduce motion persist, applied before first paint", async ({ page }) => {
    await page.emulateMedia({ colorScheme: "light" });
    await enrolGuest(page, "sw");
    await page.goto("/settings");
    const theme = page.getByRole("radiogroup", { name: "Theme" });
    await expect(theme.getByRole("radio", { name: "System" })).toBeChecked();
    await theme.getByRole("radio", { name: "Dark" }).check();
    await saved(page, "Theme: dark. Saved.");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await page.getByRole("switch", { name: /Reduce motion/ }).check();
    await saved(page, "Reduce motion on. Saved.");

    // On the next load the boot script sets both before the page paints (no flash of light).
    const seen: string[] = [];
    page.on("console", (m) => seen.push(m.text()));
    await page.addInitScript(() => {
      document.addEventListener("readystatechange", () => {
        if (document.readyState === "interactive") console.log(`theme-at-parse:${document.documentElement.getAttribute("data-theme")}:${document.documentElement.getAttribute("data-motion")}`);
      });
    });
    await page.reload();
    await expect.poll(() => seen.find((s) => s.startsWith("theme-at-parse:"))).toBe("theme-at-parse:dark:reduce");
    await expect(page.getByRole("radiogroup", { name: "Theme" }).getByRole("radio", { name: "Dark" })).toBeChecked();
    // Kept on the learner too, so it follows them to another device after signing in.
    const stored = (await (await page.request.get("/api/v1/me/settings")).json()) as { settings: { theme: string; reduce_motion: boolean } };
    expect(stored.settings).toMatchObject({ theme: "dark", reduce_motion: true });
    // And it's not only this page: /learn loads dark too.
    await page.goto("/learn");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

    await page.goto("/settings");
    await page.getByRole("radiogroup", { name: "Theme" }).getByRole("radio", { name: "System" }).check();
    await saved(page, "Theme: system. Saved.");
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  });

  test("test mic: hears the (fake) microphone and sends nothing", async ({ page }) => {
    await enrolGuest(page, "sw");
    await page.goto("/settings");
    const writes: string[] = [];
    page.on("request", (r) => {
      if (r.method() !== "GET") writes.push(`${r.method()} ${r.url()}`);
    });
    await page.getByRole("button", { name: "Test mic" }).click();
    const mic = page.locator("[data-mic]");
    await expect(mic).toHaveAttribute("data-mic", /listening|heard|silent/, { timeout: 10_000 });
    await expect(mic).toHaveAttribute("data-mic", /heard|silent/, { timeout: 10_000 });
    await expect(page.getByRole("button", { name: "Test again" })).toBeVisible();
    expect(writes).toEqual([]);
  });
});

async function enrolViaApi(page: Page): Promise<void> {
  const res = await page.request.post("/api/v1/enrolments", {
    headers: { "X-CSRF-Token": await csrf(page) },
    data: { lang: "sw", goal: "travel", daily_min: 10, level: "new", timezone: "Africa/Nairobi" },
  });
  expect(res.ok(), await res.text()).toBe(true);
}
