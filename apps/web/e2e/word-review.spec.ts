/**
 * R-10 word review e2e against the real API, database and loaded content (CI:
 * SERVE_PENDING_CONTENT=false). The Kiswahili queue holds the AI candidate words (P3), grouped by
 * topic. A Kiswahili lead reviews three words with the keyboard only: approves one (a lead's
 * approval verifies it, so its word page shows it), corrects one (its English meaning only: tests
 * never write language content), rejects one (R, then 1 = not a real word). A non-lead's approval
 * of the next word is the first of two, and the word stays pending (no word page). axe in light
 * and dark. Also: a generated item's "Prompt template sha256" stays inside its card (the demo bug).
 *
 * Reviewers are made with the admin CLI and sign in by magic link, once (beforeAll); the tests run
 * serially and pick their words from the queue at the time, so a retry uses fresh words.
 */
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { expectNoAxeViolations, grantReviewer, signIn } from "./helpers";

interface Facet {
  value: string;
  count: number;
}
interface WordQueue {
  tasks: Array<{ id: string; lexeme_id: string | null; title: string; approvals: number; approvals_needed: number }>;
  total: number;
  facets: { topics: Facet[]; sources: Facet[] } | null;
}

const queue = async (page: Page, params: string): Promise<WordQueue> => {
  const res = await page.request.get(`/api/v1/reviewer/queue?${params}`);
  expect(res.ok(), await res.text()).toBe(true);
  return (await res.json()) as WordQueue;
};

/** The current word's heading ("Kiswahili word, 3 of 30 in Food: …"), and its card's word id. */
const heading = (page: Page) => page.getByRole("heading", { level: 2, name: /^Kiswahili word, / });
const card = (page: Page) => page.locator("article[data-lexeme-id]");
const status = (page: Page) => page.locator("[data-word-status]");

/** The card is interactive (the key listener attaches on hydration): J moves on, K comes back. */
async function whenInteractive(page: Page): Promise<void> {
  const first = await card(page).getAttribute("data-lexeme-id");
  await expect(async () => {
    await page.keyboard.press("j");
    await expect(card(page)).not.toHaveAttribute("data-lexeme-id", first!, { timeout: 1_000 });
  }).toPass({ timeout: 20_000 });
  await page.keyboard.press("k");
  await expect(card(page)).toHaveAttribute("data-lexeme-id", first!);
}

test.describe("R-10 word review", () => {
  test.describe.configure({ mode: "serial" });

  let contexts: BrowserContext[] = [];
  let lead: Page;
  let other: Page;
  let topic = "";

  test.beforeAll(async ({ browser }, testInfo) => {
    const run = `${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}`;
    const leadEmail = `e2e-words-lead-${run}@example.com`;
    const otherEmail = `e2e-words-reviewer-${run}@example.com`;
    grantReviewer(leadEmail, "sw", { lead: true });
    grantReviewer(otherEmail, "sw");
    contexts = [await signIn(browser, leadEmail, testInfo), await signIn(browser, otherEmail, testInfo)];
    lead = await contexts[0]!.newPage();
    other = await contexts[1]!.newPage();
    // The AI candidate topic with the most words waiting (each batch is one topic, P3).
    const facets = (await queue(lead, "lang=sw&kind=lexeme&source=ai-candidate&limit=1")).facets!;
    topic = [...facets.topics].sort((a, b) => b.count - a.count)[0]!.value;
    expect(facets.topics.find((f) => f.value === topic)!.count).toBeGreaterThanOrEqual(4);
  });

  test.afterAll(async () => {
    for (const c of contexts) await c.close();
  });

  test("the desk links to word review with the words waiting", async () => {
    await lead.goto("/reviewer?lang=sw");
    const link = lead.getByRole("link", { name: /^Review words \(\d+\)$/ });
    await expect(link).toHaveAttribute("href", "/reviewer/words?lang=sw");
    await link.click();
    await lead.waitForURL((url) => url.pathname === "/reviewer/words" && url.searchParams.get("lang") === "sw");
    await expect(lead.getByRole("heading", { level: 1, name: "Word review" })).toBeVisible();
  });

  test("a lead approves, corrects and rejects three words by keyboard; the approved word is on its word page", async () => {
    await lead.goto(`/reviewer/words?lang=sw&topic=${topic}&source=ai-candidate`);
    await expect(heading(lead)).toBeVisible();
    await expect(lead.locator("[data-word-progress]")).toHaveText(/^1 of \d+ in /);
    await expect(lead.getByText("You lead this language: your approval counts as two and verifies the word.")).toBeVisible();
    await whenInteractive(lead);
    const ids: string[] = [];
    const texts: string[] = [];
    const remember = async () => {
      ids.push((await card(lead).getAttribute("data-lexeme-id"))!);
      texts.push((await card(lead).locator("h2 [lang]").textContent())!);
    };

    // 1. A: approved, and verified at once (a lead's approval counts as two).
    await remember();
    await lead.keyboard.press("a");
    await expect(status(lead)).toHaveText(`Approved “${texts[0]}”. It's verified now.`);
    await expect(heading(lead)).toBeFocused();
    await expect(card(lead)).not.toHaveAttribute("data-lexeme-id", ids[0]!);

    // 2. E: correct the English meaning (focus starts in the word field; Tab to the meaning), Enter saves.
    await remember();
    await lead.keyboard.press("e");
    await expect(lead.getByLabel("Word or phrase", { exact: true })).toBeFocused();
    await lead.keyboard.press("Tab");
    await expect(lead.getByLabel("What it means (English)", { exact: true })).toBeFocused();
    await lead.keyboard.press("ControlOrMeta+a");
    await lead.keyboard.type("[meaning corrected in an e2e test]");
    await lead.keyboard.press("Enter");
    await expect(status(lead)).toHaveText(`Corrected “${texts[1]}” (revision 2). It's verified now.`);
    await expect(heading(lead)).toBeFocused();

    // 3. R, then 1: rejected as not a real word.
    await remember();
    await lead.keyboard.press("r");
    await expect(lead.getByRole("group", { name: "Why reject it? Press 1 to 4" })).toBeVisible();
    await lead.keyboard.press("1");
    await expect(status(lead)).toHaveText(`Rejected “${texts[2]}”: not a real word. Learners won't see it.`);
    await expect(heading(lead)).toBeFocused();
    await expect(lead.locator("[data-word-progress]")).toHaveText(/ · 3 decided$/);
    const list = lead.getByRole("navigation", { name: "Words in this list" });
    for (const [i, outcome] of ["approve", "edit", "reject"].entries()) {
      await expect(list.locator(`button[data-outcome="${outcome}"]`).filter({ hasText: texts[i]! })).toHaveCount(1);
    }

    // Learners: the approved word has its page; the corrected one too, with its new meaning; the
    // rejected one doesn't.
    await lead.goto(`/lexicon/${encodeURIComponent(ids[0]!)}`);
    await expect(lead.getByRole("heading", { level: 1, name: texts[0], exact: true })).toBeVisible();
    const corrected = (await (await lead.request.get(`/api/v1/lexicon/${encodeURIComponent(ids[1]!)}`)).json()) as { word: { gloss_en: string; trust: string } };
    expect(corrected.word).toMatchObject({ gloss_en: "[meaning corrected in an e2e test]", trust: "verified" });
    expect((await lead.request.get(`/api/v1/lexicon/${encodeURIComponent(ids[2]!)}`)).status()).toBe(404);
  });

  test("a non-lead's approval is the first of two: the word stays pending", async () => {
    await other.goto(`/reviewer/words?lang=sw&topic=${topic}&source=ai-candidate`);
    await expect(heading(other)).toBeVisible();
    await expect(other.getByText("Your approval is the first of two; another reviewer confirms it.")).toBeVisible();
    await whenInteractive(other);
    const id = (await card(other).getAttribute("data-lexeme-id"))!;
    const text = (await card(other).locator("h2 [lang]").textContent())!;
    await other.keyboard.press("a");
    await expect(status(other)).toHaveText(`Approved “${text}”: 1 of 2 approvals. Another reviewer checks it next.`);
    expect((await other.request.get(`/api/v1/lexicon/${encodeURIComponent(id)}`)).status()).toBe(404);
    // The lead sees it waiting with one approval of two.
    const waiting = (await queue(lead, `lang=sw&kind=lexeme&topic=${topic}&source=ai-candidate&limit=100`)).tasks.find((t) => t.lexeme_id === id);
    expect(waiting).toMatchObject({ approvals: 1, approvals_needed: 2 });
  });

  for (const colorScheme of ["light", "dark"] as const) {
    test(`axe on /reviewer/words (${colorScheme}), with the reason picker open`, async () => {
      await other.emulateMedia({ colorScheme });
      await other.goto(`/reviewer/words?lang=sw&topic=${topic}`);
      await expect(other.locator("html")).toHaveAttribute("data-theme", colorScheme);
      await expect(heading(other)).toBeVisible();
      await expectNoAxeViolations(other);
      await whenInteractive(other);
      await other.keyboard.press("r");
      await expect(other.getByRole("group", { name: "Why reject it? Press 1 to 4" })).toBeVisible();
      await expectNoAxeViolations(other);
      await other.keyboard.press("Escape");
    });
  }

  test("a generated item's prompt template sha256 stays inside its card", async () => {
    const items = (await queue(other, "lang=sw&kind=item&limit=100")).tasks;
    let found: string | null = null;
    for (const t of items) {
      const detail = (await (await other.request.get(`/api/v1/reviewer/tasks/${t.id}`)).json()) as { provenance?: Record<string, unknown> };
      if (typeof detail.provenance?.prompt_template_sha256 === "string") {
        found = t.id;
        break;
      }
    }
    test.skip(found === null, "no generated item waiting in this run");
    for (const width of [1440, 390]) {
      await other.setViewportSize({ width, height: 900 });
      await other.goto(`/reviewer?lang=sw&task=${found}`);
      const article = other.locator(`article[data-task-id="${found}"]`);
      const copy = article.getByRole("button", { name: "Copy prompt template sha256" });
      await expect(copy).toBeVisible();
      const value = article.locator('dd:has(button[aria-label="Copy prompt template sha256"]) [data-long-value]');
      expect(await value.getAttribute("title")).toMatch(/^[0-9a-f]{64}$/);
      // Cut with an ellipsis inside the card: the value and its Copy button end within it.
      const box = (await article.boundingBox())!;
      for (const part of [value, copy]) {
        const b = (await part.boundingBox())!;
        expect(b.x + b.width).toBeLessThanOrEqual(box.x + box.width);
      }
    }
  });
});
