/**
 * R-13 (owner decision 14), end to end: the owner uploads a listening-test bundle on
 * /admin/listening, makes invite links, and a listener with no account answers a blind pair; the
 * results then count one listener. Real API, database and storage. The bundle is built here as
 * `eval_voice --bundle` writes it: sine-wave WAVs and placeholder texts ("Pair one"), no
 * Kenyan-language content. axe in light and dark on both pages.
 */
import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations, grantAdmin, signIn } from "./helpers";

/** 16-bit mono PCM WAV of a sine tone. */
function sineWav(freq: number, seconds = 0.6, rate = 24_000): Buffer {
  const n = Math.round(seconds * rate);
  const data = Buffer.alloc(n * 2);
  for (let i = 0; i < n; i++) data.writeInt16LE(Math.round(6000 * Math.sin((2 * Math.PI * freq * i) / rate)), i * 2);
  const head = Buffer.alloc(44);
  head.write("RIFF", 0, "latin1");
  head.writeUInt32LE(36 + data.length, 4);
  head.write("WAVEfmt ", 8, "latin1");
  head.writeUInt32LE(16, 16);
  head.writeUInt16LE(1, 20);
  head.writeUInt16LE(1, 22);
  head.writeUInt32LE(rate, 24);
  head.writeUInt32LE(rate * 2, 28);
  head.writeUInt16LE(2, 32);
  head.writeUInt16LE(16, 34);
  head.write("data", 36, "latin1");
  head.writeUInt32LE(data.length, 40);
  return Buffer.concat([head, data]);
}

const CRC_TABLE = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});
function crc32(buf: Buffer): number {
  let c = 0xffffffff;
  for (const b of buf) c = CRC_TABLE[(c ^ b) & 0xff]! ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/** A zip with stored (uncompressed) entries. */
function zip(files: Array<[string, Buffer]>): Buffer {
  const locals: Buffer[] = [];
  const centrals: Buffer[] = [];
  let offset = 0;
  for (const [name, body] of files) {
    const nameBuf = Buffer.from(name, "utf8");
    const crc = crc32(body);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(body.length, 18);
    local.writeUInt32LE(body.length, 22);
    local.writeUInt16LE(nameBuf.length, 26);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE(20, 4);
    central.writeUInt16LE(20, 6);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(body.length, 20);
    central.writeUInt32LE(body.length, 24);
    central.writeUInt16LE(nameBuf.length, 28);
    central.writeUInt32LE(offset, 42);
    locals.push(local, nameBuf, body);
    centrals.push(central, nameBuf);
    offset += 30 + nameBuf.length + body.length;
  }
  const dir = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(files.length, 8);
  end.writeUInt16LE(files.length, 10);
  end.writeUInt32LE(dir.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, dir, end]);
}

function bundle(title: string): Buffer {
  const manifest = {
    format: "tamka-listening/1",
    lang: "kln-nandi",
    title,
    created_at: new Date().toISOString(),
    pairs: [
      { pair_id: "e2e-1", text: "Pair one", system: "finetuned", a: "clips/c1.wav", b: "clips/c2.wav", real: "A" },
      { pair_id: "e2e-2", text: "Pair two", system: "finetuned", a: "clips/c3.wav", b: "clips/c4.wav", real: "B" },
    ],
  };
  return zip([
    ["manifest.json", Buffer.from(JSON.stringify(manifest), "utf8")],
    ["clips/c1.wav", sineWav(220)],
    ["clips/c2.wav", sineWav(330)],
    ["clips/c3.wav", sineWav(240)],
    ["clips/c4.wav", sineWav(360)],
  ]);
}

async function axeLightAndDark(page: Page): Promise<void> {
  await page.emulateMedia({ colorScheme: "light" });
  await page.reload();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expectNoAxeViolations(page);
  await page.emulateMedia({ colorScheme: "dark" });
  await page.reload();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expectNoAxeViolations(page);
  await page.emulateMedia({ colorScheme: "light" });
}

test("an admin invites listeners and a listener answers a blind pair", async ({ browser }, testInfo) => {
  const stamp = `${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}`;
  const email = `e2e-listening-${stamp}@example.com`;
  grantAdmin(email);
  const context = await signIn(browser, email, testInfo);
  const page = await context.newPage();

  await page.goto("/admin/listening");
  await expect(page.getByRole("heading", { level: 1, name: "Listening tests" })).toBeVisible();
  await axeLightAndDark(page);

  const title = `E2E listening ${stamp}`;
  await page.getByLabel(/Listening bundle/).setInputFiles({ name: "listening-bundle.zip", mimeType: "application/zip", buffer: bundle(title) });
  const uploaded = page.waitForResponse((r) => r.url().endsWith("/api/v1/admin/listening") && r.request().method() === "POST");
  await page.getByRole("button", { name: "Upload" }).click();
  expect((await uploaded).status()).toBe(200);
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();

  await page.getByLabel("How many links").fill("5");
  await page.getByRole("button", { name: "Create invite links" }).click();
  const links = page.locator("[data-invite-url]");
  await expect(links).toHaveCount(5);
  await expect(page.getByRole("status")).toContainText("aren't shown again");
  const url = (await links.first().textContent()) ?? "";
  expect(url).toMatch(/\/listen\/[A-Za-z0-9_-]{40,}$/);
  await expectNoAxeViolations(page);

  // The listener: a fresh browser, no session.
  const listenerContext = await browser.newContext();
  const listener = await listenerContext.newPage();
  await listener.goto(new URL(url).pathname);
  await expect(listener.getByRole("heading", { level: 1, name: title })).toBeVisible();
  await expect(listener.getByRole("radiogroup")).toHaveCount(2);
  const html = await listener.content();
  expect(html).not.toContain("finetuned");
  await listener.getByRole("radiogroup").first().getByRole("radio", { name: "A" }).check();
  await expect(listener.getByRole("status")).toHaveText("Saved pair 1.");
  await expect(listener.getByText("1 of 2 pairs answered")).toBeVisible();
  await axeLightAndDark(listener);
  // The answer survived the reloads.
  await expect(listener.getByText("1 of 2 pairs answered")).toBeVisible();
  await listenerContext.close();

  // The results count one listener.
  await page.reload();
  await expect(page.getByText(/1 listener has answered/)).toBeVisible();
  await expect(page.getByRole("table", { name: "Results by voice (system)" })).toContainText("finetuned");

  // Closing the test stops the links.
  await page.getByRole("button", { name: "Close the test" }).click();
  await expect(page.getByRole("status")).toContainText("Every link has stopped working");
  const gone = await page.request.get(`/api/v1/listen/${new URL(url).pathname.split("/").pop()}`);
  expect(gone.status()).toBe(404);

  // Clean up: deleting the test removes its clips and answers.
  page.once("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "Delete the test" }).click();
  await expect(page).toHaveURL(/\/admin\/listening$/);
  await expect(page.getByRole("link", { name: title })).toHaveCount(0);
  await context.close();
});
