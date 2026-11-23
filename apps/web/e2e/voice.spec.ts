/**
 * M7-08 reviewer recording, end to end: real API, database and object storage (SeaweedFS in CI),
 * and Chromium's fake microphone (playwright.config.ts launch args). A Gĩkũyũ reviewer opens a
 * pending item that needs audio, agrees to the one-time voice consent, records, uploads, replays
 * and deletes; then records again and withdraws, which deletes everything.
 *
 * Uses ki.u01.l02 (lesson.spec.ts approves ki.u01.l01, so the two never share tasks).
 */
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { expectNoAxeViolations, grantReviewer, recordableTask, signIn, type VoiceTaskDetail as Detail } from "./helpers";

async function taskDetail(page: Page, id: string): Promise<Detail> {
  return (await (await page.request.get(`/api/v1/reviewer/tasks/${id}`)).json()) as Detail;
}

/** Record ~1.5 s from the fake microphone and upload it. */
async function recordAndUpload(page: Page, recorder: ReturnType<Page["locator"]>): Promise<void> {
  await recorder.getByRole("button", { name: /^(Record|Record again)$/ }).click();
  await expect(recorder.getByText(/Recording: \d+ of 10 seconds/)).toBeVisible();
  await page.waitForTimeout(1_500);
  await recorder.getByRole("button", { name: "Stop" }).click();
  await expect(recorder.getByRole("button", { name: "Play your take" })).toBeVisible();
  const uploaded = page.waitForResponse((r) => r.url().endsWith("/recording") && r.request().method() === "POST");
  await recorder.getByRole("button", { name: "Upload", exact: true }).click();
  expect((await uploaded).status()).toBe(201);
  await expect(recorder.getByRole("button", { name: "Play your recording" })).toBeVisible();
}

test.describe("M7-08 reviewer recording", () => {
  test.describe.configure({ mode: "serial" });
  let context: BrowserContext;
  let page: Page;

  test.beforeAll(async ({ browser }, testInfo) => {
    const email = `e2e-voice-${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
    grantReviewer(email, "ki");
    context = await signIn(browser, email, testInfo);
    await context.grantPermissions(["microphone"]);
    page = await context.newPage();
  });

  test.afterAll(async () => {
    await context.close();
  });

  test("consent once, then record, upload, replay and delete", async () => {
    const detail = await recordableTask(page);
    expect(detail.voice.consent).toBe(false);
    await page.goto(`/reviewer?lang=ki&task=${detail.task.id}`);
    const card = page.locator(`article[data-task-id="${detail.task.id}"]`);
    const recorder = card.locator("[data-recorder]");
    await expect(recorder.getByRole("heading", { name: "Record it in your voice" })).toBeVisible();
    await expect(recorder.getByText(detail.voice.text!, { exact: true })).toHaveAttribute("lang", "ki");
    await expect(page.locator("[data-voice-consent]")).toHaveAttribute("data-voice-consent", "none");

    // No consent yet: Record opens the dialog instead of the microphone.
    await recorder.getByRole("button", { name: "Record", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Lend your voice to Gĩkũyũ" });
    await expect(dialog).toBeVisible();
    await expectNoAxeViolations(page, '[role="dialog"]');
    await dialog.getByRole("button", { name: "Continue" }).click();
    const consent = page.getByRole("dialog", { name: "Before you record" });
    const agree = consent.getByRole("button", { name: "Agree and continue" });
    await expect(agree).toBeDisabled();
    await expect(consent.getByRole("checkbox", { checked: true })).toHaveCount(0);
    await consent.getByRole("checkbox", { name: /18 or over/ }).check();
    await expect(agree).toBeDisabled();
    await consent.getByRole("checkbox", { name: /train its speech models/ }).check();
    await expectNoAxeViolations(page, '[role="dialog"]');
    await agree.click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.locator("[data-voice-consent]")).toHaveAttribute("data-voice-consent", "given");

    await recordAndUpload(page, recorder);
    let after = await taskDetail(page, detail.task.id);
    expect(after.voice.recording).not.toBeNull();
    expect(after.item.audio_source).toBe("native");

    // Replay the uploaded clip from storage (no error means the browser could play it).
    await recorder.getByRole("button", { name: "Play your recording" }).click();
    await expect(recorder.getByRole("alert")).toHaveCount(0);

    // It survives a reload, and can be deleted.
    await page.reload();
    await expect(recorder.getByRole("button", { name: "Play your recording" })).toBeVisible();
    await recorder.getByRole("button", { name: "Delete recording" }).click();
    await expect(recorder.getByRole("status")).toContainText("Recording deleted");
    after = await taskDetail(page, detail.task.id);
    expect(after.voice.recording).toBeNull();
  });

  test("withdrawing consent deletes every recording", async () => {
    const detail = await recordableTask(page);
    await page.goto(`/reviewer?lang=ki&task=${detail.task.id}`);
    const recorder = page.locator(`article[data-task-id="${detail.task.id}"] [data-recorder]`);
    await recordAndUpload(page, recorder);

    const voice = page.locator("[data-voice-consent]");
    await expect(voice).toContainText("1 recording in Tamka");
    await voice.getByRole("button", { name: "Withdraw voice consent" }).click();
    await voice.getByRole("button", { name: "Yes, withdraw and delete" }).click();
    await expect(voice.getByRole("status")).toHaveText("Consent withdrawn. 1 recording deleted.");
    await expect(recorder.getByRole("button", { name: "Play your recording" })).toHaveCount(0);
    const after = await taskDetail(page, detail.task.id);
    expect(after.voice).toMatchObject({ consent: false, recording: null });
  });
});
