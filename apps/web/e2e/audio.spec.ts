/**
 * P2 audio, end to end: real API (ffmpeg transcodes the upload), database and object storage
 * (SeaweedFS in CI), Chromium's fake microphone. A Nandi reviewer opens "Needs audio", sees the
 * counts, records a word straight from the queue, and learners then hear it in the lesson item
 * that says exactly the word and on the word page. The clip is stored as Ogg Opus.
 *
 * Uses the word "Kongoi missing" (kln-nandi.u01.l02); lesson.spec.ts checks kln-nandi.u01.l01 has
 * no audio, so the two never touch the same lesson.
 */
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { expectNoAxeViolations, grantReviewer, signIn } from "./helpers";

const WORD = "kln-nandi.kongoi_missing";
const ITEM = "kln-nandi.u01.l02.i02"; // choose_meaning "Kongoi missing": says exactly the word

interface Served {
  audio_source?: string | null;
  audio_url?: string | null;
}

async function lessonItem(page: Page): Promise<Served> {
  const lesson = (await (await page.request.get("/api/v1/lessons/kln-nandi.u01.l02")).json()) as { items: Array<Served & { id: string }> };
  return lesson.items.find((i) => i.id === ITEM)!;
}

test.describe("P2 Needs audio", () => {
  test.describe.configure({ mode: "serial" });
  let context: BrowserContext;
  let page: Page;

  test.beforeAll(async ({ browser }, testInfo) => {
    const email = `e2e-audio-${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
    grantReviewer(email, "kln-nandi");
    context = await signIn(browser, email, testInfo);
    await context.grantPermissions(["microphone"]);
    page = await context.newPage();
  });

  test.afterAll(async () => {
    await context.close();
  });

  test("record a Nandi word from the queue; learners hear it in the lesson and on the word page", async () => {
    await page.goto("/reviewer/audio?lang=kln-nandi");
    const counts = page.getByRole("list", { name: "Native audio so far" });
    await expect(counts).toContainText(/Nandi: \d+ of \d+ words? (has|have) native audio/);
    const entry = page.locator(`[data-target-id="${WORD}"]`);
    await expect(entry).toBeVisible();
    await expectNoAxeViolations(page);

    await entry.click();
    const card = page.locator(`[data-needs-audio-target="${WORD}"]`);
    await expect(card.getByRole("heading", { name: "Record this Nandi word" })).toBeFocused();
    const recorder = card.locator("[data-recorder]");
    await expect(recorder.getByText("Kongoi missing", { exact: true })).toHaveAttribute("lang", "kln");
    // The count grows as the Units builder adds lessons that use this word.
    await expect(recorder).toContainText(/also plays in \d+ lesson items?/);

    // One-time consent, as on a task card.
    await recorder.getByRole("button", { name: "Record", exact: true }).click();
    await page.getByRole("dialog", { name: "Lend your voice to Nandi" }).getByRole("button", { name: "Continue" }).click();
    const consent = page.getByRole("dialog", { name: "Before you record" });
    await consent.getByRole("checkbox", { name: /18 or over/ }).check();
    await consent.getByRole("checkbox", { name: /train its speech models/ }).check();
    await consent.getByRole("button", { name: "Agree and continue" }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);

    await recorder.getByRole("button", { name: "Record", exact: true }).click();
    await expect(recorder.getByText(/Recording: \d+ of 10 seconds/)).toBeVisible();
    await page.waitForTimeout(1_500);
    await recorder.getByRole("button", { name: "Stop" }).click();
    const uploaded = page.waitForResponse((r) => r.url().endsWith(`/reviewer/lexemes/${WORD}/recording`) && r.request().method() === "POST");
    await recorder.getByRole("button", { name: "Upload", exact: true }).click();
    const res = await uploaded;
    expect(res.status()).toBe(201);
    const rec = (await res.json()) as { lexeme_id: string; content_type: string; url: string };
    expect(rec).toMatchObject({ lexeme_id: WORD, content_type: "audio/ogg; codecs=opus" });
    await expect(recorder.getByRole("button", { name: "Play your recording" })).toBeVisible();

    // The stored object is Ogg Opus.
    const clip = await page.request.get(rec.url);
    expect(clip.ok()).toBe(true);
    expect((await clip.body()).subarray(0, 4).toString("latin1")).toBe("OggS");

    // Learners hear it in the item that says the word, and on the word page.
    expect(await lessonItem(page)).toMatchObject({ audio_source: "native" });
    const word = (await (await page.request.get(`/api/v1/lexicon/${WORD}`)).json()) as { word: Served };
    expect(word.word.audio_source).toBe("native");

    // The count goes up and the word leaves the queue.
    await page.reload();
    await expect(page.locator(`[data-target-id="${WORD}"]`)).toHaveCount(0);

    await expect(counts).toContainText(/Nandi: [1-9]\d* of/);

    // Deleting the recording takes it away from learners again.
    const voice = (await (await page.request.get(`/api/v1/reviewer/lexemes/${WORD}/voice`)).json()) as { recording: { id: string } };
    const csrf = (await context.cookies()).find((c) => c.name === "tamka_csrf")?.value ?? "";
    const del = await page.request.delete(`/api/v1/reviewer/recordings/${voice.recording.id}`, { headers: { "X-CSRF-Token": csrf } });
    expect(del.status()).toBe(204);
    expect((await lessonItem(page)).audio_url ?? null).toBeNull();
  });
});
