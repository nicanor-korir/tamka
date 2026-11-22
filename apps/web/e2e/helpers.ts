/** Shared e2e helpers: course answers from content/ (the source of truth), keyboard answering, axe. */
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

export interface ContentItem {
  id: string;
  type: string;
  answer: { options?: string[]; correct?: number; accepted?: string[]; pairs?: Array<[string, string]> };
}
interface Unit {
  lessons: Array<{ id: string; items: ContentItem[] }>;
}

const CONTENT = path.resolve(__dirname, "../../../content");
export function itemsOf(file: string): Map<string, ContentItem> {
  const unit = JSON.parse(readFileSync(path.join(CONTENT, file), "utf8")) as Unit;
  return new Map(unit.lessons.flatMap((l) => l.items).map((i) => [i.id, i]));
}
export const SW = itemsOf("sw/unit-01-greetings.json");
export const KI = itemsOf("ki/unit-01-greetings.json");

export const player = (page: Page) => page.locator("main[data-item-id]");
export const feedback = (page: Page) => page.getByRole("status");

/** The current item's id and type, once the player shows one. */
export async function current(page: Page): Promise<{ id: string; type: string }> {
  const main = player(page);
  await expect(main).toBeVisible();
  return { id: (await main.getAttribute("data-item-id"))!, type: (await main.getAttribute("data-item-type"))! };
}

/** The option texts in the order shown (the server shuffles them). */
export async function optionTexts(page: Page): Promise<string[]> {
  const buttons = await page.getByRole("group", { name: "Answers", exact: true }).getByRole("button").all();
  return Promise.all(buttons.map(async (b) => (await b.locator("span").first().textContent()) ?? ""));
}

/**
 * Answers the current item correctly with the keyboard only, then continues. With
 * `{ advance: false }` it stops on the feedback sheet (e.g. to report the item).
 */
export async function answerByKeyboard(page: Page, items: Map<string, ContentItem>, { advance = true }: { advance?: boolean } = {}): Promise<string> {
  const { id, type } = await current(page);
  const item = items.get(id);
  if (!item) throw new Error(`${id} isn't in the content file`);
  const { answer } = item;

  if (type === "choose_meaning" || type === "choose_target") {
    const want = answer.options![answer.correct!]!;
    const texts = await optionTexts(page);
    const index = texts.indexOf(want);
    expect(index, `${want} among ${texts.join(" | ")}`).toBeGreaterThanOrEqual(0);
    await page.keyboard.press(String(index + 1));
  } else if (type === "listen_type") {
    await expect(page.getByLabel("Your answer", { exact: true })).toBeFocused();
    await page.keyboard.type(answer.accepted![0]!);
  } else if (type === "match_pairs") {
    const left = await page.locator('[data-side="left"] [data-text]').allTextContents();
    const right = await page.locator('[data-side="right"] [data-text]').allTextContents();
    for (const [l, r] of answer.pairs!) {
      const li = left.indexOf(l);
      const ri = right.indexOf(r);
      expect(li, `tile ${l}`).toBeGreaterThanOrEqual(0);
      expect(ri, `tile ${r}`).toBeGreaterThanOrEqual(0);
      // Left tiles are keys 1…n, right tiles n+1…2n. Keys match instantly; the server re-grades.
      await page.keyboard.press(String(li + 1));
      await page.keyboard.press(String(left.length + ri + 1));
    }
  } else {
    throw new Error(`unexpected item type ${type}`);
  }

  await expect(page.getByRole("button", { name: "Check", exact: true })).toBeEnabled();
  await page.keyboard.press("Enter");
  await expect(feedback(page)).toBeVisible();
  await expect(feedback(page)).not.toContainText("Not quite");
  if (!advance) return type;
  await page.keyboard.press("Enter");
  // Wait for the sheet to go, so the next read sees the next item.
  await expect(page.locator(".tk-feedback")).toHaveCount(0);
  return type;
}

/** axe on the whole page, or only inside `include` (e.g. an open modal sheet: the page behind is inert). */
export async function expectNoAxeViolations(page: Page, include?: string) {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const builder = new AxeBuilder({ page });
  if (include) builder.include(include);
  const results = await builder.analyze();
  expect(results.violations, JSON.stringify(results.violations.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target) })), null, 2)).toEqual([]);
}


/** Starts a guest and enrols it through the API (same cookies as the page), skipping the onboarding UI. */
export async function enrolGuest(page: Page, lang = "sw"): Promise<void> {
  const guest = await page.request.post("/api/v1/session/guest");
  expect(guest.ok()).toBe(true);
  const csrf = (await page.context().cookies()).find((c) => c.name === "tamka_csrf")?.value;
  expect(csrf).toBeTruthy();
  const res = await page.request.post("/api/v1/enrolments", {
    headers: { "X-CSRF-Token": csrf! },
    data: { lang, goal: "family", daily_min: 10, level: "new", timezone: "Africa/Nairobi" },
  });
  expect(res.ok()).toBe(true);
}

/**
 * Magic-link emails: the API runs with EMAIL_PROVIDER=console and EMAIL_OUTBOX_DIR=e2e/.outbox
 * (playwright.config.ts) and writes each email there as `{to, subject, text, html, link}`.
 */
export const OUTBOX = path.resolve(__dirname, ".outbox");

/** The newest magic link sent to `email`, or null. File names start with a timestamp: name order is send order. */
export function newestLink(email: string): string | null {
  let files: string[];
  try {
    files = readdirSync(OUTBOX)
      .filter((f) => f.endsWith(".json"))
      .sort();
  } catch {
    return null;
  }
  const links = files
    .map((f) => JSON.parse(readFileSync(path.join(OUTBOX, f), "utf8")) as { to: string; link?: string })
    .filter((m) => m.to.toLowerCase() === email.toLowerCase() && m.link)
    .map((m) => m.link!);
  return links.at(-1) ?? null;
}
