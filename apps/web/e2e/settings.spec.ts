/**
 * M8-03 Profile and settings (/settings): the settings reach the server (strict tildes changes
 * server-side grading), each course has its own daily goal and reason (M8-03b), "Download my data"
 * holds only the learner's own data, "Delete account" closes the account at once and signing in
 * within 30 days offers to restore it (owner, 2026-11-24), the theme persists without a flash, the
 * mic test uploads nothing, and the pages are axe-clean in light and dark (the delete dialog and
 * the restore offer too). Screenshots: settings-user-*, settings-delete-*, settings-restore-*,
 * settings-goals-*.
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { approveLesson, completeLessonViaApi, enrolGuest, expectNoAxeViolations, grantReviewer, newestLink, signIn, SW } from "./helpers";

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

  test("each course has its own daily goal and learning reason (M8-03b)", async ({ page }) => {
    await enrolGuest(page, "sw");
    const res = await page.request.post("/api/v1/enrolments", {
      headers: { "X-CSRF-Token": await csrf(page) },
      data: { lang: "kln-nandi", goal: "travel", daily_min: 5, level: "new", timezone: "Africa/Nairobi" },
    });
    expect(res.ok(), await res.text()).toBe(true);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/settings#learning");
    const sw = page.getByRole("radiogroup", { name: "Kiswahili Daily goal", exact: true });
    const nandi = page.getByRole("radiogroup", { name: "Nandi Daily goal", exact: true });
    await expect(sw.getByRole("radio", { name: "10 min", exact: true })).toBeChecked();
    await expect(nandi.getByRole("radio", { name: "5 min", exact: true })).toBeChecked();
    await sw.getByRole("radio", { name: "15 min", exact: true }).check();
    await saved(page, "Kiswahili daily goal: 15 minutes. Saved.");
    await expect(nandi.getByRole("radio", { name: "5 min", exact: true })).toBeChecked();
    await page.getByRole("combobox", { name: "Nandi Why you're learning" }).selectOption("school");
    await saved(page, "Nandi: School or exams. Saved.");
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await expectNoAxeViolations(page);
      await page.locator("#learning").screenshot({ path: path.join(OUT, `settings-goals-desktop-${colorScheme}.png`) });
    }

    // Stored per course, and each course's ring on /learn uses its own goal.
    const me = (await (await page.request.get("/api/v1/me")).json()) as { enrolments: Array<{ lang: string; daily_min: number; goal: string }> };
    expect(Object.fromEntries(me.enrolments.map((e) => [e.lang, [e.daily_min, e.goal]]))).toEqual({ sw: [15, "family"], "kln-nandi": [5, "school"] });
    const ring = async (lang: string) => ((await (await page.request.get(`/api/v1/courses/${lang}/path`)).json()) as { stats: { daily_min: number } }).stats.daily_min;
    expect([await ring("sw"), await ring("kln-nandi")]).toEqual([15, 5]);
    // The reason only words a line on /learn.
    await page.goto("/learn?lang=kln-nandi");
    await expect(page.locator("[data-reason]")).toHaveText("You're learning Nandi for school or exams. Change");
  });

  test("delete account: closed at once, and signing in within 30 days offers to restore it", async ({ browser }, testInfo) => {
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
    await expect(dialog).toContainText(/Your account will be deleted on \d{1,2} \w+ \d{4}\. Until then you can restore it by signing in\./);
    const confirm = dialog.getByRole("button", { name: "Delete my account" });
    await expect(confirm).toBeDisabled();
    await dialog.getByLabel("Type “delete” to confirm").fill("delete");
    await confirm.click();
    await page.waitForURL(/\/settings\?deleted=/);
    await expect(page.getByText(/Your account is closed and will be deleted on \d{1,2} \w+ \d{4}\./)).toBeVisible();
    await expect(page.getByText("You haven't started yet")).toBeVisible();

    // Closed at once: this browser's session (cookie cleared) and any copy of it stop working.
    expect((await page.request.get("/api/v1/me")).status()).toBe(401);
    await ctx.close();

    // Signing in again with a magic link doesn't sign in: it offers to restore the account.
    const again = await browser.newContext({ baseURL: testInfo.project.use.baseURL });
    const back = await again.newPage();
    await back.setViewportSize({ width: 1440, height: 900 });
    await back.goto("/save?intent=login");
    await back.getByLabel("Email", { exact: true }).fill(email);
    await back.getByRole("button", { name: "Send me a link", exact: true }).click();
    await expect(back.getByRole("heading", { level: 1, name: "Check your email" })).toBeVisible();
    await back.goto(newestLink(email)!);
    await expect(back.getByRole("heading", { level: 1, name: "Restore your account?" })).toBeFocused();
    await expect(back.getByText(/Your account is scheduled for deletion on \d{1,2} \w+ \d{4}\. Restore it\?/)).toBeVisible();
    expect(((await (await back.request.get("/api/v1/me")).json()) as { kind: string }).kind).toBe("guest");
    for (const colorScheme of ["light", "dark"] as const) {
      await back.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await expectNoAxeViolations(back);
      await back.screenshot({ path: path.join(OUT, `settings-restore-desktop-${colorScheme}.png`) });
    }

    // Restore: everything is back as it was, and this browser is signed in.
    await back.getByRole("button", { name: "Restore my account" }).click();
    await back.waitForURL((url) => url.pathname === "/learn");
    const me = (await (await back.request.get("/api/v1/me")).json()) as { id: string; kind: string; enrolments: Array<{ lang: string }>; roles: string[] };
    expect(me).toMatchObject({ id: before, kind: "user" });
    expect(me.enrolments.map((e) => e.lang)).toEqual(["sw"]);
    expect(me.roles).toContain("reviewer");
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
