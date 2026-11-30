/**
 * Design pass (owner 2026-11-23): the playable landing card (graded in the browser, nothing
 * logged), hero copy and chips from GET /v1/languages, /learn for a brand-new learner (Start here,
 * key phrases, unit progress, phrase of the day, the locked next unit), the unit banner's contrast
 * in both themes, the lexicon's play / "No audio yet", one-line badge and grouping, and the word page.
 */
import { expect, test, type Page } from "@playwright/test";
import { enrolGuest, expectNoAxeViolations } from "./helpers";

interface DemoOut {
  item: { id: string; text: string; options: string[]; correct: number };
  lesson: { id: string; lang: string; lang_name: string; unit_title: string; est_minutes: number };
}

/** The sample a slide shows: the first slide is Kiswahili's (L-01: one slide per live language). */
async function demo(page: Page, lang = "sw"): Promise<DemoOut> {
  const res = await page.request.get(`/api/v1/demo/item?lang=${lang}`);
  expect(res.ok()).toBe(true);
  return (await res.json()) as DemoOut;
}

test.describe("landing: the playable hero card", () => {
  test("pick, Check, feedback; no request to /api/v1/attempts (or any API write)", async ({ page }) => {
    const sent: string[] = [];
    page.on("request", (req) => {
      const url = new URL(req.url());
      if (url.pathname.startsWith("/api/") && (req.method() !== "GET" || url.pathname.startsWith("/api/v1/attempts"))) sent.push(`${req.method()} ${url.pathname}`);
    });
    const { item, lesson } = await demo(page);
    // Reduced motion: the slider never moves by itself, so slow hydration can't swap the card mid-test.
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/");
    const sample = page.getByRole("region", { name: "Sample lesson", exact: true });
    const check = sample.getByRole("button", { name: "Check", exact: true });
    await expect(check).toBeDisabled();
    const wrong = item.options.findIndex((_, i) => i !== item.correct);
    const answers = sample.getByRole("group", { name: "Answers", exact: true }).getByRole("button");
    // Clicked before hydration, a tap does nothing yet: retry until the option is selected.
    await expect(async () => {
      await answers.nth(wrong).click();
      await expect(answers.nth(wrong)).toHaveAttribute("aria-pressed", "true", { timeout: 1_000 });
    }).toPass({ timeout: 20_000 });
    await check.click();
    const sheet = sample.getByRole("status");
    await expect(sheet.getByRole("heading", { name: "Not quite", exact: true })).toBeVisible();
    await expect(sheet).toContainText(`${item.text} means “${item.options[item.correct]}”.`);
    await sheet.getByRole("button", { name: "Try again", exact: true }).click();
    await answers.nth(item.correct).click();
    await sample.getByRole("button", { name: "Check", exact: true }).click();
    await expect(sample.getByRole("status").getByRole("heading", { name: "Correct!", exact: true })).toBeVisible();
    await expect(sample.getByRole("link", { name: `Try the whole lesson · ${lesson.est_minutes} min`, exact: true })).toHaveAttribute("href", `/lesson/${lesson.id}`);
    await page.waitForTimeout(500);
    expect(sent).toEqual([]);
    await expectNoAxeViolations(page);
  });

  // L-01: the try-it card slides across the live languages (Kiswahili, Nandi beta).
  const shown = (page: Page) => page.locator('[aria-roledescription="slide"]:not([aria-hidden])');
  /** Hydrated: the slides go aria-live="off" once the client knows motion is allowed and rotation runs. */
  const hydrated = (page: Page) => expect(page.locator('[aria-roledescription="carousel"] [aria-live="off"]')).toHaveCount(1, { timeout: 20_000 });

  test("slider: auto-advances after 5 s, language buttons and Pause/Play, no axe violations", async ({ page }) => {
    const nandi = await demo(page, "kln-nandi");
    await page.clock.install();
    await page.goto("/");
    const carousel = page.getByRole("region", { name: "Try a sample question", exact: true });
    const picker = carousel.getByRole("group", { name: "Sample language", exact: true });
    await expect(picker.getByRole("button")).toHaveText(["Kiswahili", "Nandi"]);
    await hydrated(page);
    await expect(shown(page)).toHaveAttribute("data-lang", "sw");
    await expect(shown(page)).toContainText("Kiswahili · Greetings · try it", { ignoreCase: true });
    await page.clock.fastForward(5_100);
    await expect(shown(page)).toHaveAttribute("data-lang", "kln-nandi");
    const sample = page.getByRole("region", { name: "Sample lesson", exact: true });
    await expect(sample.getByText(`${nandi.lesson.lang_name} · ${nandi.lesson.unit_title} · try it`, { exact: true })).toBeVisible();
    await expect(sample.locator("p", { hasText: nandi.item.text }).first()).toHaveAttribute("lang", "kln");
    await expect(sample.getByRole("link", { name: /^Try the whole lesson/ })).toHaveAttribute("href", `/lesson/${nandi.lesson.id}`);
    await page.clock.fastForward(5_100);
    await expect(shown(page)).toHaveAttribute("data-lang", "sw");
    // Pause stops it; the language buttons jump.
    await carousel.getByRole("button", { name: "Pause slides", exact: true }).click();
    await page.clock.fastForward(12_000);
    await expect(shown(page)).toHaveAttribute("data-lang", "sw");
    await expect(page.locator('[aria-roledescription="carousel"] [aria-live="polite"]')).toHaveCount(1);
    await picker.getByRole("button", { name: "Nandi", exact: true }).click();
    await expect(shown(page)).toHaveAttribute("data-lang", "kln-nandi");
    await expect(picker.getByRole("button", { name: "Nandi", exact: true })).toHaveAttribute("aria-current", "true");
    for (const b of await picker.getByRole("button").all()) {
      const box = (await b.boundingBox())!;
      expect(box.height).toBeGreaterThanOrEqual(44);
    }
    // Let the fade finish (CSS transitions run on real time, not page.clock): mid-fade text fails contrast.
    await expect(shown(page)).toHaveCSS("opacity", "1");
    await expect(page.locator('[aria-roledescription="slide"][aria-hidden="true"]')).toHaveCSS("visibility", "hidden");
    await expectNoAxeViolations(page);
  });

  test("slider: hovering the card stops auto-advance for good", async ({ page }) => {
    await page.clock.install();
    await page.goto("/");
    await hydrated(page);
    await shown(page).hover();
    await page.clock.fastForward(20_000);
    await expect(shown(page)).toHaveAttribute("data-lang", "sw");
    await expect(page.getByRole("button", { name: "Play slides", exact: true })).toBeVisible();
  });

  test("slider: finishing the Kiswahili question moves on to Nandi after a beat", async ({ page }) => {
    const sw = await demo(page, "sw");
    const nandi = await demo(page, "kln-nandi");
    await page.goto("/");
    await hydrated(page);
    const sample = page.getByRole("region", { name: "Sample lesson", exact: true });
    await sample.getByRole("group", { name: "Answers", exact: true }).getByRole("button").nth(sw.item.correct).click();
    await sample.getByRole("button", { name: "Check", exact: true }).click();
    await expect(sample.getByRole("status").getByRole("heading", { name: "Correct!", exact: true })).toBeVisible();
    await expect(shown(page)).toHaveAttribute("data-lang", "sw");
    await expect(shown(page)).toHaveAttribute("data-lang", "kln-nandi", { timeout: 6_000 });
    await expect(sample.locator("p", { hasText: nandi.item.text }).first()).toBeVisible();
    // Finishing the last one ends there: no wrap back.
    await sample.getByRole("group", { name: "Answers", exact: true }).getByRole("button").nth(nandi.item.correct).click();
    await sample.getByRole("button", { name: "Check", exact: true }).click();
    await expect(sample.getByRole("status").getByRole("heading", { name: "Correct!", exact: true })).toBeVisible();
    await page.waitForTimeout(3_500);
    await expect(shown(page)).toHaveAttribute("data-lang", "kln-nandi");
  });

  test("slider: under reduced motion nothing moves by itself and there's no Pause/Play", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.clock.install();
    await page.goto("/");
    const picker = page.getByRole("group", { name: "Sample language", exact: true });
    await expect(picker.getByRole("button")).toHaveCount(2);
    await expect(page.getByRole("button", { name: /^(Pause|Play) slides$/ })).toBeHidden();
    await page.clock.fastForward(20_000);
    await expect(shown(page)).toHaveAttribute("data-lang", "sw");
    await expect(page.locator('[aria-roledescription="carousel"] [aria-live="polite"]')).toHaveCount(1);
    await expect(async () => {
      await picker.getByRole("button", { name: "Nandi", exact: true }).click();
      await expect(shown(page)).toHaveAttribute("data-lang", "kln-nandi", { timeout: 1_000 });
    }).toPass({ timeout: 20_000 });
  });

  for (const width of [390, 1440]) {
    test(`hero chips: available, then on the way (dashed), no chip alone on a line (${width} px)`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      const langs = (await (await page.request.get("/api/v1/languages")).json()) as Array<{ name: string; status: string }>;
      await page.goto("/");
      const now = page.getByRole("list", { name: "Learn now", exact: true }).getByRole("listitem");
      const soon = page.getByRole("list", { name: "On the way", exact: true }).getByRole("listitem");
      await expect(now).toHaveCount(langs.filter((l) => l.status !== "coming_soon").length);
      await expect(soon).toHaveCount(langs.filter((l) => l.status === "coming_soon").length);
      for (const chip of await soon.all()) await expect(chip).toHaveCSS("border-top-style", "dashed");
      // Each row fits on one line, so no chip is left alone on the next.
      for (const row of [now, soon]) {
        const tops = new Set(await row.evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().top))));
        expect(tops.size, `chips on ${tops.size} lines`).toBe(1);
      }
      // The copy names only what's available.
      const lead = page.locator("p", { hasText: "Five-minute, voice-first lessons in" });
      for (const l of langs) {
        if (l.status === "coming_soon") await expect(lead).toContainText(new RegExp(`with .*${l.name}.* on the way`));
        else await expect(lead).toContainText(new RegExp(`lessons in .*${l.name}`));
      }
    });
  }
});

test.describe("/learn for a brand-new learner", () => {
  test("Start here, key phrases, unit progress, phrase of the day, the locked next unit", async ({ page }) => {
    await enrolGuest(page, "sw");
    const path = (await (await page.request.get("/api/v1/courses/sw/path")).json()) as {
      units: Array<{ id: string; title: string; word_count: number; lessons: Array<{ id: string; title: string; est_minutes: number; key_phrase: { text: string; gloss_en: string } | null }> }>;
    };
    const first = path.units[0]!.lessons[0]!;
    await page.goto("/learn");
    const start = page.getByRole("region", { name: "Start here", exact: true });
    await expect(start.getByText(first.key_phrase!.text, { exact: true })).toHaveAttribute("lang", "sw");
    await expect(start.getByText(first.key_phrase!.gloss_en, { exact: true })).toBeVisible();
    await expect(start.getByRole("link", { name: `Start lesson · ${first.est_minutes} min`, exact: true })).toHaveAttribute("href", `/lesson/${first.id}`);
    // Nothing to say yet: no streak, goal or review cards.
    for (const name of ["Start your streak", "No reviews due"]) await expect(page.getByRole("heading", { name, exact: true })).toHaveCount(0);
    await expect(page.getByRole("heading", { name: /^Daily goal/ })).toHaveCount(0);
    // Key phrases under the nodes, and the unit's progress and size in its banner.
    const unit = page.getByRole("region", { name: path.units[0]!.title, exact: true });
    for (const lesson of path.units[0]!.lessons) if (lesson.key_phrase) await expect(unit.locator(".tk-node-detail", { hasText: lesson.key_phrase.text })).toBeVisible();
    await expect(unit.getByText(`0 of ${path.units[0]!.lessons.length} lessons · ${path.units[0]!.word_count} words`, { exact: true })).toBeVisible();
    // The phrase of the day, unless it's the Start here phrase.
    const today = (await (await page.request.get("/api/v1/courses/sw/phrase-of-the-day")).json()) as { phrase: { id: string; text: string } };
    if (today.phrase.text !== first.key_phrase!.text) {
      const card = page.getByRole("region", { name: "Phrase of the day", exact: true });
      await expect(card.getByText(today.phrase.text, { exact: true })).toBeVisible();
      await expect(card.getByRole("link", { name: `Word page: ${today.phrase.text}`, exact: true })).toHaveAttribute("href", `/lexicon/${today.phrase.id}`);
    }
    await expect(page.locator('section[data-state="locked"] .tk-node.is-locked').first()).toBeVisible();
    await expectNoAxeViolations(page);
  });

  for (const colorScheme of ["light", "dark"] as const) {
    test(`unit banner text is at least 4.5:1 on its fill (${colorScheme}, Kiswahili and Nandi)`, async ({ page }) => {
      await page.emulateMedia({ colorScheme });
      for (const lang of ["sw", "kln-nandi"]) {
        await enrolGuest(page, lang);
        await page.goto(`/learn?lang=${lang}`);
        const ratio = await page.locator("main section:not([data-state]) > div").first().evaluate((el) => {
          const rgb = (c: string) => (c.match(/\d+(\.\d+)?/g) ?? []).slice(0, 3).map(Number);
          const lum = ([r, g, b]: number[]) =>
            [r!, g!, b!].map((v) => v / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)).reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i]!, 0);
          const s = getComputedStyle(el);
          const [a, b] = [lum(rgb(s.backgroundColor)), lum(rgb(s.color))];
          return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
        });
        expect(ratio, `${lang} banner in ${colorScheme}`).toBeGreaterThanOrEqual(4.5);
      }
    });
  }
});

test.describe("lexicon and the word page", () => {
  test("every card plays or says No audio yet; groups by language; opens the word page", async ({ page }) => {
    await page.goto("/lexicon");
    const words = page.getByRole("region", { name: "Words", exact: true });
    const cards = words.getByRole("article");
    await expect(cards.first()).toBeVisible();
    await expect(words.locator("article [data-audio], article [data-no-audio]")).toHaveCount(await cards.count());
    // "All languages": one header per language with its count (other tests may verify words
    // meanwhile, so the shape is checked, not exact numbers). Pages are ordered by language, so
    // the first page (24 words) can hold Nandi only (33 verified words since 2026-11-25): Load
    // more until Kiswahili and its "Asante" are in the list.
    await expect(words.getByRole("heading", { level: 2, name: /^Nandi \d+ words?$/ })).toBeVisible();
    const kiswahili = words.getByRole("heading", { level: 2, name: /^Kiswahili \d+ words?$/ });
    const asante = words.getByRole("link", { name: "Asante", exact: true });
    const more = words.getByRole("link", { name: "Load more", exact: true });
    for (let i = 0; i < 10 && !((await kiswahili.isVisible()) && (await asante.isVisible())); i++) {
      const before = await cards.count();
      await more.click();
      await expect.poll(() => cards.count()).toBeGreaterThan(before);
    }
    await expect(kiswahili).toBeVisible();
    await expect(asante).toBeVisible();
    // No "Checked by" line: the badge says it ("Verified · 1 Kiswahili speaker").
    await expect(words.getByText(/^Checked by/)).toHaveCount(0);
    await expect(words.getByRole("button", { name: /^Verified( · \d+ \S+ speakers?)?: what does this mean\?$/ }).first()).toBeVisible();

    await asante.click();
    await page.waitForURL("**/lexicon/sw.asante");
    await expect(page.getByRole("heading", { level: 1, name: "Asante", exact: true })).toHaveAttribute("lang", "sw");
    await expect(page.getByRole("region", { name: "Taught in", exact: true }).getByRole("link").first()).toHaveAttribute("href", /^\/lesson\//);
    await expect(page.getByRole("region", { name: "Your memory", exact: true })).toContainText("haven't practised");
    await expect(page.getByRole("region", { name: "In use", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Report a problem", exact: true }).click();
    const report = page.getByRole("dialog", { name: "Report a problem", exact: true });
    await expect(report).toBeVisible();
    await expectNoAxeViolations(page, '[role="dialog"]');
    await page.keyboard.press("Escape");
    await expectNoAxeViolations(page);
  });

  test("an unknown word is a 404", async ({ page }) => {
    const res = await page.goto("/lexicon/sw.does_not_exist");
    expect(res?.status()).toBe(404);
  });
});
