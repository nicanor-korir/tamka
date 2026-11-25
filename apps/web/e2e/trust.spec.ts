/**
 * M5 trust loop e2e against the real API, database and loaded content (CI: SERVE_PENDING_CONTENT=false;
 * Kiswahili unit 2 has 7 pending items, so 7 open review tasks after the load):
 * (a) a learner reports an item from the lesson feedback sheet → (b) it's at the top of two sw
 * reviewers' queues (above the lesson items and the words); both approve (A) → the learner's
 * /learn shows the in-app note; (c) two approvals on a pending unit-2 item put it in its lesson;
 * (d) a correction (E) makes revision 2, needing one more approval; (e) /lexicon search, chips and
 * the no-JS form; (f) axe in light and dark on /reviewer, /lexicon, the report sheet and the badge
 * explainer; (g) M7-07: a reviewer suggests a word, can't decide it themselves, the other reviewer
 * approves it on their desk, learners don't see it yet.
 *
 * Reviewers are made with the admin CLI (`uv run python -m tamka.admin grant … reviewer --lang sw`)
 * and sign in by magic link. The API allows 5 sign-in links per IP per hour, so the two reviewers
 * sign in once per attempt (beforeAll) and the reviewer tests share them, serially.
 *
 * The Kiswahili queue also holds hundreds of AI candidate word tasks (P3), and the API returns at
 * most 100 tasks: each test finds its own task by id, or in the queue narrowed to lesson items
 * (`kind=item`), never by its place in the whole queue.
 */
import path from "node:path";
import { expect, test, type BrowserContext, type Locator, type Page } from "@playwright/test";
import { SW, answerByKeyboard, current, enrolGuest, expectNoAxeViolations, grantReviewer, signIn } from "./helpers";

interface QueueTask {
  id: string;
  kind: string;
  item_id: string | null;
  approvals: number;
  approvals_needed: number;
  reports: number;
}

function grantSwReviewer(email: string): void {
  grantReviewer(email, "sw");
}

/** The Kiswahili queue as the API returns it (at most 100 tasks); `kind` narrows it (docs/05). */
async function swQueue(page: Page, kind: "item" | "lexeme"): Promise<QueueTask[]> {
  const res = await page.request.get(`/api/v1/reviewer/queue?lang=sw&kind=${kind}&limit=100`);
  expect(res.ok()).toBe(true);
  return ((await res.json()) as { tasks: QueueTask[] }).tasks;
}

async function lessonItemIds(page: Page, lessonId: string): Promise<string[]> {
  const res = await page.request.get(`/api/v1/lessons/${lessonId}`);
  expect(res.ok()).toBe(true);
  return ((await res.json()) as { items: Array<{ id: string }> }).items.map((i) => i.id);
}

/** The open task card, by its task id. */
const taskCard = (page: Page, taskId: string) => page.locator(`article[data-task-id="${taskId}"]`);
const notice = (page: Page) => page.getByRole("main").locator(".tk-banner");

/**
 * Waits until a server-rendered task card has hydrated: before that its decision keys do nothing
 * (the key listener is attached on mount), and a key pressed too early is lost. Its correction
 * toggle opens once the card is interactive; it is closed again, so the card is as it was.
 */
async function whenInteractive(card: Locator): Promise<void> {
  const toggle = card.locator('button[aria-expanded][aria-controls$="-editor"]');
  await expect(async () => {
    if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "true", { timeout: 1_000 });
  }).toPass({ timeout: 20_000 });
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
}

/** Opens a task on /reviewer and presses a decision key with focus on the card heading (not a field). */
async function decideByKey(page: Page, taskId: string, key: "a" | "e"): Promise<string> {
  await page.goto(`/reviewer?lang=sw&task=${taskId}`);
  const card = taskCard(page, taskId);
  await expect(card).toBeVisible();
  await whenInteractive(card);
  await card.getByRole("heading", { level: 2 }).focus();
  await page.keyboard.press(key);
  await expect(notice(page)).toBeVisible();
  return (await notice(page).textContent()) ?? "";
}

test.describe("M5 trust loop: reports, reviewer queue, decisions", () => {
  test.describe.configure({ mode: "serial" });

  let reviewers: BrowserContext[] = [];
  let r1: Page;
  let r2: Page;

  test.beforeAll(async ({ browser }, testInfo) => {
    const run = `${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}`;
    const emails = [1, 2].map((n) => `e2e-reviewer${n}-${run}@example.com`);
    for (const email of emails) grantSwReviewer(email);
    reviewers = [];
    for (const email of emails) reviewers.push(await signIn(browser, email, testInfo));
    r1 = await reviewers[0]!.newPage();
    r2 = await reviewers[1]!.newPage();
  });

  test.afterAll(async () => {
    for (const context of reviewers) await context.close();
  });

  test("(a, b) a learner's report tops the queue; two approvals resolve it and the learner gets a note", async ({ page }) => {
    // (a) Report the first item of Kiswahili lesson 1 from its feedback sheet.
    await enrolGuest(page, "sw");
    await page.goto("/lesson/sw.u01.l01");
    const { id: itemId } = await current(page);
    await answerByKeyboard(page, SW, { advance: false });
    const sheet = page.locator(".tk-feedback");
    await expect(sheet.getByRole("button", { name: "Native-verified: what does this mean?", exact: true })).toBeVisible();
    await sheet.getByRole("button", { name: "Report a problem", exact: true }).click();
    const report = page.getByRole("dialog", { name: "Report a problem", exact: true });
    await report.getByRole("radio", { name: "Sounds unnatural", exact: true }).check();
    await report.getByLabel("Tell us more (optional)", { exact: true }).fill("e2e: please check this one");
    await report.getByRole("button", { name: "Send report", exact: true }).click();
    await expect(report.getByText("Thanks — a reviewer will look at it.", { exact: true })).toBeVisible();
    await report.getByRole("button", { name: "Done", exact: true }).click();
    await expect(report).toHaveCount(0);
    // The lesson is where it was: same item, feedback still showing.
    await expect(page.locator("main[data-item-id]")).toHaveAttribute("data-item-id", itemId);
    await expect(page.getByRole("button", { name: "Continue", exact: true })).toBeVisible();

    // (b) Reported tasks come first (priority 10): everything above ours is a reported task too.
    await r1.goto("/reviewer?lang=sw");
    const queue = r1.getByRole("navigation", { name: "Queue", exact: true });
    const ours = queue.locator(`button[data-item-id="${itemId}"]`);
    await expect(ours).toBeVisible();
    await expect(ours.getByText(/^\d+ reports?$/)).toBeVisible();
    const items = await queue.getByRole("button").all();
    const index = await (async () => {
      for (let i = 0; i < items.length; i++) if ((await items[i]!.getAttribute("data-item-id")) === itemId) return i;
      return -1;
    })();
    expect(index).toBeGreaterThanOrEqual(0);
    for (const above of items.slice(0, index)) await expect(above.getByText(/^\d+ reports?$/)).toBeVisible();
    const taskId = (await ours.getAttribute("data-task-id"))!;

    // Reviewer 1 opens it from the queue and approves with A.
    await ours.click();
    const card = taskCard(r1, taskId);
    await expect(card.getByRole("heading", { level: 2, name: "Is this natural Kiswahili?", exact: true })).toBeFocused();
    // A retry reports the same item again, so the task can quote this note more than once.
    await expect(card.getByText("e2e: please check this one", { exact: false }).first()).toBeVisible();
    await r1.keyboard.press("a");
    await expect(notice(r1)).toContainText("Approved");
    // A retry may find an earlier attempt's approval already on this task.
    if (!(await notice(r1).textContent())?.includes("verified now")) {
      await expect(notice(r1)).toHaveText("Approved: 1 of 2 approvals. Another reviewer checks it next.");
      expect(await decideByKey(r2, taskId, "a")).toBe("Approved. It's verified now, so learners will see it in lessons.");
    }

    // The learner hears back on /learn, and Dismiss marks the note seen.
    await page.goto("/learn");
    const notes = page.getByRole("region", { name: "Updates on your reports", exact: true });
    const note = notes.getByText("A reviewer checked the item you reported and kept it as it was.", { exact: true });
    await expect(note).toBeVisible();
    await notes.getByRole("button", { name: /^Dismiss/ }).first().click();
    await expect(note).toHaveCount(0);
    await page.reload();
    await expect(page.getByRole("region", { name: "Updates on your reports", exact: true })).toHaveCount(0);
  });

  test("(c) two approvals put a pending Kiswahili unit 2 item into its lesson", async ({ page }) => {
    const task = (await swQueue(r1, "item")).find((t) => t.kind === "new_content" && t.item_id?.startsWith("sw.u02.") && t.approvals === 0);
    expect(task, "an untouched pending sw unit 2 task").toBeTruthy();
    const itemId = task!.item_id!;
    const lessonId = itemId.split(".").slice(0, 3).join(".");

    await enrolGuest(page, "sw");
    expect(await lessonItemIds(page, lessonId)).not.toContain(itemId);

    expect(await decideByKey(r1, task!.id, "a")).toBe("Approved: 1 of 2 approvals. Another reviewer checks it next.");
    expect(await lessonItemIds(page, lessonId)).not.toContain(itemId);
    expect(await decideByKey(r2, task!.id, "a")).toBe("Approved. It's verified now, so learners will see it in lessons.");
    expect(await lessonItemIds(page, lessonId)).toContain(itemId);
  });

  test("(d) a correction (E) makes revision 2, which needs one more approval", async () => {
    const task = (await swQueue(r1, "item")).find((t) => t.kind === "new_content" && t.item_id?.startsWith("sw.u02.") && t.approvals === 0);
    expect(task, "an untouched pending sw unit 2 task").toBeTruthy();
    const itemId = task!.item_id!;

    await r1.goto(`/reviewer?lang=sw&task=${task!.id}`);
    const card = taskCard(r1, task!.id);
    await expect(card).toBeVisible();
    await whenInteractive(card);
    const addCorrection = card.getByRole("button", { name: "Add a correction", exact: true });
    await expect(addCorrection).toHaveAttribute("aria-expanded", "false");
    await addCorrection.focus();
    await r1.keyboard.press("Enter");
    await expect(addCorrection).toHaveAttribute("aria-expanded", "true");
    await expect(card.getByRole("group", { name: "Your correction (optional)", exact: true })).toBeVisible();
    // English only: reviewers' target-language fixes come from native speakers, not tests.
    await card.getByLabel("Explanation for learners", { exact: true }).fill("Reviewed in an automated test.");
    // Keys don't fire while typing in the field.
    await r1.keyboard.press("e");
    await expect(card.getByLabel("Explanation for learners", { exact: true })).toHaveValue("Reviewed in an automated test.e");
    await card.getByLabel("Explanation for learners", { exact: true }).fill("Reviewed in an automated test.");
    await card.getByRole("heading", { level: 2 }).focus();
    await r1.keyboard.press("e");
    await expect(notice(r1)).toHaveText("Correction saved as revision 2. It has your approval (1 of 2) and needs 1 more.");

    // Reviewer 2 sees the revision task with one approval of two, on revision 2 (a lesson item, so
    // it comes before the word tasks; docs/05 → reviewer queue).
    const revision = (await swQueue(r2, "item")).find((t) => t.item_id === itemId);
    expect(revision).toMatchObject({ kind: "revision", approvals: 1, approvals_needed: 2 });
    const detail = (await (await r2.request.get(`/api/v1/reviewer/tasks/${revision!.id}`)).json()) as { item: { revision: number; trust: string; explanation: string } };
    expect(detail.item).toMatchObject({ revision: 2, trust: "pending_review", explanation: "Reviewed in an automated test." });
  });

  test("(g) M7-07: another reviewer approves a suggested word, and learners don't see it", async ({ page }, testInfo) => {
    // A bracketed placeholder, not a Kiswahili word: tests never invent language content.
    const word = `[e2e word ${Date.now()}-${testInfo.retry}]`;
    await r1.goto("/reviewer?lang=sw");
    await r1.getByRole("link", { name: "Suggest a word", exact: true }).click();
    await r1.waitForURL((url) => url.pathname === "/reviewer/suggest");
    await expect(r1.getByRole("heading", { level: 1, name: "Suggest a word", exact: true })).toBeVisible();
    await expectNoAxeViolations(r1);
    await r1.getByLabel("Word or phrase", { exact: true }).fill(word);
    await r1.getByLabel("What it means", { exact: true }).fill("a placeholder from an automated test");
    await r1.screenshot({ path: path.resolve(__dirname, "../screenshots/reviewer-suggest-desktop-light.png"), fullPage: true });
    const created = r1.waitForResponse((res) => res.request().method() === "POST" && new URL(res.url()).pathname === "/api/v1/reviewer/lexemes");
    await r1.getByRole("button", { name: "Send suggestion", exact: true }).click();
    const suggestion = await created;
    expect(suggestion.status()).toBe(201);
    const { task_id: taskId } = (await suggestion.json()) as { task_id: string };
    await expect(r1.getByRole("heading", { name: "Thank you! Your word is waiting for review", exact: true })).toBeVisible();

    // The suggester can't decide it (it's left out of their queue, docs/05; the API tests check
    // the queue, which here also holds hundreds of candidate words); the other reviewer can.
    const csrf = (await reviewers[0]!.cookies()).find((c) => c.name === "tamka_csrf")?.value ?? "";
    const own = await r1.request.post(`/api/v1/reviewer/tasks/${taskId}/decision`, {
      headers: { "X-CSRF-Token": csrf },
      data: { decision: "approve", reasons: [] },
    });
    expect(own.status()).toBe(403);
    expect(((await own.json()) as { error: { code: string } }).error.code).toBe("own_suggestion");
    await r2.goto(`/reviewer?lang=sw&task=${taskId}`);
    const card = taskCard(r2, taskId);
    // The word, first in the card (the recorder repeats it as the text to read once it loads).
    await expect(card.getByText(word, { exact: true }).first()).toBeVisible();
    await r2.screenshot({ path: path.resolve(__dirname, "../screenshots/reviewer-word-task-desktop-light.png"), fullPage: true });
    await whenInteractive(card);
    await card.getByRole("heading", { level: 2 }).focus();
    await r2.keyboard.press("a");
    await expect(notice(r2)).toHaveText("Approved: 1 of 2 approvals. Another reviewer checks the word next.");

    // Pending: the public lexicon doesn't have it.
    const lexicon = await page.request.get(`/api/v1/lexicon?q=${encodeURIComponent("e2e word")}`);
    expect(lexicon.ok()).toBe(true);
    const ids = ((await lexicon.json()) as { items: Array<{ text: string }> }).items.map((w) => w.text);
    expect(ids).not.toContain(word);
  });

  for (const colorScheme of ["light", "dark"] as const) {
    test(`(f) axe on /reviewer with a task open (${colorScheme})`, async () => {
      await r1.emulateMedia({ colorScheme });
      await r1.goto("/reviewer?lang=sw");
      await expect(r1.locator("html")).toHaveAttribute("data-theme", colorScheme);
      await expect(r1.locator("article[data-task-id]")).toBeVisible();
      await expectNoAxeViolations(r1);
    });
  }

  test("learners can't open /reviewer", async ({ page }) => {
    await enrolGuest(page, "sw");
    await page.goto("/reviewer");
    await expect(page.getByRole("heading", { level: 1, name: "Reviewing needs a reviewer account", exact: true })).toBeVisible();
    await expect(page.getByRole("link", { name: "Log in", exact: true })).toHaveAttribute("href", "/save?intent=login");
  });
});

/** Verified words for `q` in `lang`, per the public API (what a learner may see). */
async function verifiedCount(page: Page, q: string, lang: string): Promise<number> {
  const res = await page.request.get(`/api/v1/lexicon?q=${encodeURIComponent(q)}&lang=${lang}&limit=24&verified=true`);
  return ((await res.json()) as { total: number }).total;
}

test.describe("M5-05: lexicon", () => {
  test("(e) search as you type, across languages, and the language chips", async ({ page }) => {
    await page.goto("/lexicon");
    await expect(page.getByRole("heading", { level: 1, name: "Lexicon", exact: true })).toBeVisible();
    const search = page.getByRole("searchbox", { name: "Search the lexicon", exact: true });

    // Filled before hydration, the input has no handler yet: retype until the URL follows.
    await expect(async () => {
      await search.fill("");
      await search.fill("chamgei");
      await expect(page).toHaveURL((url) => url.searchParams.get("q") === "chamgei", { timeout: 2_000 });
    }).toPass({ timeout: 20_000 });
    await expect(words(page).locator('.term[lang="kln"]', { hasText: /^Chamgei$/ })).toBeVisible();

    await search.fill("thank");
    await expect(page).toHaveURL((url) => url.searchParams.get("q") === "thank");
    const kongoi = words(page).locator('.term[lang="kln"]', { hasText: /^Kongoi$/ });
    await expect(words(page).locator('.term[lang="sw"]', { hasText: /^Asante$/ })).toBeVisible();
    await expect(kongoi).toBeVisible();
    // Gĩkũyũ is back in review (owner trust audit, R-01): learners see only words a reviewer has
    // verified since. Other tests in this run verify some (to unlock a Gĩkũyũ lesson), so compare
    // with the API at this moment rather than assume none.
    await expect(words(page).locator('.term[lang="ki"]')).toHaveCount(await verifiedCount(page, "thank", "ki"));

    await page.getByRole("navigation", { name: "Languages", exact: true }).getByRole("link", { name: "Nandi", exact: true }).click();
    await expect(page).toHaveURL((url) => url.searchParams.get("lang") === "kln-nandi" && url.searchParams.get("q") === "thank");
    await expect(kongoi).toBeVisible();
    await expect(words(page).locator('.term:not([lang="kln"])')).toHaveCount(0);
    // Every card has a badge.
    await expect(words(page).getByRole("article")).toHaveCount(await words(page).locator(".tk-trust[data-trust]").count());
  });

  test("exact word count, Soon chips, no default tags, part of speech behind Details", async ({ page }) => {
    const api = (await (await page.request.get("/api/v1/lexicon?q=thank&limit=24&verified=true")).json()) as {
      total: number;
      words_by_lang: Record<string, number>;
    };
    await page.goto("/lexicon?q=thank");
    await expect(words(page).getByRole("status")).toHaveText(`${api.total} ${api.total === 1 ? "word" : "words"} for “thank”`);

    const chips = page.getByRole("navigation", { name: "Languages", exact: true });
    // A language with no verified words for the query (Gĩkũyũ after R-01, unless another test in
    // this run verified some) has a disabled "Soon" chip, not a link.
    if (!api.words_by_lang.ki) {
      const gikuyu = chips.getByRole("link", { name: "Gĩkũyũ Soon", exact: true });
      await expect(gikuyu).toHaveAttribute("aria-disabled", "true");
      await expect(gikuyu).not.toHaveAttribute("href", /.*/);
    }
    for (const [code, n] of Object.entries(api.words_by_lang)) {
      if (n > 0) continue;
      const soon = chips.locator(`[data-soon][aria-disabled="true"]`).filter({ hasText: "Soon" });
      await expect(soon.first()).toBeVisible();
      await expect(chips.locator(`a[href*="lang=${code}"]`)).toHaveCount(0);
    }

    await expect(words(page).locator(".tk-tag", { hasText: /^(standard|neutral)$/ })).toHaveCount(0);
    const card = words(page).getByRole("article").first();
    const summary = card.locator("summary");
    if (await summary.count()) {
      await summary.focus();
      await page.keyboard.press("Enter");
      await expect(card.getByText("Part of speech", { exact: true })).toBeVisible();
    }
  });

  test("Lexicon is live in the app navigation", async ({ page }) => {
    await enrolGuest(page, "sw");
    await page.goto("/learn");
    await page.getByRole("navigation", { name: "App", exact: true }).getByRole("link", { name: "Lexicon", exact: true }).click();
    await expect(page).toHaveURL((url) => url.pathname === "/lexicon");
  });

  test.describe("without JavaScript", () => {
    test.use({ javaScriptEnabled: false });

    test("(e) the search form is a plain GET form", async ({ page }) => {
      await page.goto("/lexicon");
      await page.getByRole("searchbox", { name: "Search the lexicon", exact: true }).fill("thank");
      await page.getByRole("button", { name: "Search", exact: true }).click();
      await page.waitForURL((url) => url.searchParams.get("q") === "thank");
      await expect(words(page).locator('.term[lang="sw"]', { hasText: /^Asante$/ })).toBeVisible();
      await expect(words(page).locator('.term[lang="ki"]')).toHaveCount(await verifiedCount(page, "thank", "ki"));
      const chip = page.getByRole("navigation", { name: "Languages", exact: true }).getByRole("link", { name: "Kiswahili", exact: true });
      await chip.click();
      await page.waitForURL((url) => url.searchParams.get("lang") === "sw" && url.searchParams.get("q") === "thank");
      await expect(chip).toHaveAttribute("aria-current", "page");
      await expect(words(page).locator('.term[lang="sw"]', { hasText: /^Asante$/ })).toBeVisible();
      await expect(words(page).locator('.term:not([lang="sw"])')).toHaveCount(0);
    });
  });
});

for (const colorScheme of ["light", "dark"] as const) {
  test.describe(`(f) axe on M5 surfaces (${colorScheme})`, () => {
    test.use({ colorScheme });

    test("lexicon and a word's badge explainer", async ({ page }) => {
      await page.goto("/lexicon?q=thank");
      await expect(page.locator("html")).toHaveAttribute("data-theme", colorScheme);
      await expect(words(page).getByRole("article").first()).toBeVisible();
      await expectNoAxeViolations(page);
      await words(page).getByRole("article").first().getByRole("button", { name: /: what does this mean\?$/ }).click();
      await expect(page.getByRole("dialog")).toBeVisible();
      await expectNoAxeViolations(page, '[role="dialog"]');
    });

    test("lesson badge explainer and report sheet", async ({ page }) => {
      await enrolGuest(page, "sw");
      await page.goto("/lesson/sw.u01.l01");
      await current(page);
      const badge = page.locator("main[data-item-id]").getByRole("button", { name: "Native-verified: what does this mean?", exact: true });
      await badge.click();
      const explainer = page.getByRole("dialog", { name: "Native-verified", exact: true });
      await expect(explainer).toBeVisible();
      await expectNoAxeViolations(page, '[role="dialog"]');
      // Escape closes it and focus goes back to the badge.
      await page.keyboard.press("Escape");
      await expect(explainer).toHaveCount(0);
      await expect(badge).toBeFocused();

      await badge.click();
      await explainer.getByRole("button", { name: "Report a problem", exact: true }).click();
      const report = page.getByRole("dialog", { name: "Report a problem", exact: true });
      await expect(report).toBeVisible();
      await expectNoAxeViolations(page, '[role="dialog"]');
      await page.keyboard.press("Escape");
      await expect(report).toHaveCount(0);
      await expect(badge).toBeFocused();
    });
  });
}

/** The lexicon's results. */
function words(page: Page) {
  return page.getByRole("region", { name: "Words", exact: true });
}
