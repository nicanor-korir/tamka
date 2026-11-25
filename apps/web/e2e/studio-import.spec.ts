/**
 * R-11, end to end: the owner imports a studio-clips zip on /admin/audio and learners then hear the
 * clip on the word page. Real API (ffmpeg transcodes the WAV to Opus), database and storage. The zip
 * is built here as `export-clips` writes it: a generated sine-wave WAV and a manifest naming the
 * verified word "Kongoi" (kln-nandi.kongoi; audio.spec.ts uses "Kongoi missing").
 */
import { createHash } from "node:crypto";
import { expect, test } from "@playwright/test";
import { expectNoAxeViolations, grantAdmin, grantReviewer, signIn } from "./helpers";

const WORD = "kln-nandi.kongoi";

/** 16-bit mono PCM WAV of a sine tone (what the studio stores). */
function sineWav(seconds = 0.8, rate = 48_000, freq = 330): Buffer {
  const n = Math.round(seconds * rate);
  const data = Buffer.alloc(n * 2);
  for (let i = 0; i < n; i++) data.writeInt16LE(Math.round(8000 * Math.sin((2 * Math.PI * freq * i) / rate)), i * 2);
  const head = Buffer.alloc(44);
  head.write("RIFF", 0, "latin1");
  head.writeUInt32LE(36 + data.length, 4);
  head.write("WAVEfmt ", 8, "latin1");
  head.writeUInt32LE(16, 16);
  head.writeUInt16LE(1, 20); // PCM
  head.writeUInt16LE(1, 22); // mono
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

function studioZip(): Buffer {
  const wav = sineWav();
  const manifest = {
    format: "tamka-studio-clips/1",
    speaker: "e2e_speaker",
    lang: "kln-nandi",
    consent: { speaker: "e2e_speaker", version: "studio-consent-v1", agreed: { adult: true, train_tts: true } },
    clips: [
      {
        lexeme_id: WORD,
        text: "Kongoi",
        line_id: "kln-nandi-548f6ccccc",
        take: 1,
        file: "clips/kln-nandi-548f6ccccc.wav",
        sha256: createHash("sha256").update(wav).digest("hex"),
        duration_s: 0.8,
      },
    ],
    skipped: [],
  };
  return zip([
    ["manifest.json", Buffer.from(JSON.stringify(manifest), "utf8")],
    ["clips/kln-nandi-548f6ccccc.wav", wav],
  ]);
}

test("an admin imports studio recordings and learners hear the word", async ({ browser }, testInfo) => {
  const email = `e2e-studio-${Date.now()}-${testInfo.workerIndex}-${testInfo.retry}@example.com`;
  grantAdmin(email);
  grantReviewer(email, "kln-nandi"); // the consent form is the reviewer desk's
  const context = await signIn(browser, email, testInfo);
  const page = await context.newPage();

  await page.goto("/admin/audio");
  const panel = page.getByRole("region", { name: "Import studio recordings" });
  await expect(panel).toContainText("Give your voice consent first");
  await expectNoAxeViolations(page);

  await panel.getByRole("button", { name: "Give voice consent" }).click();
  await page.getByRole("dialog", { name: "Lend your voice to Tamka" }).getByRole("button", { name: "Continue" }).click();
  const consent = page.getByRole("dialog", { name: "Before you record" });
  await consent.getByRole("checkbox", { name: /18 or over/ }).check();
  await consent.getByRole("checkbox", { name: /train its speech models/ }).check();
  await consent.getByRole("checkbox", { name: /Credit me by name/ }).check();
  await consent.getByLabel("Name to credit").fill("E2E Speaker");
  await consent.getByRole("button", { name: "Agree and continue" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);

  await expect(panel).toContainText("credited to E2E Speaker");
  await panel.getByLabel(/Studio zip/).setInputFiles({ name: "clips.zip", mimeType: "application/zip", buffer: studioZip() });
  const imported = page.waitForResponse((r) => r.url().includes("/admin/audio/studio-import") && r.request().method() === "POST");
  await panel.getByRole("button", { name: "Import" }).click();
  expect((await imported).status()).toBe(200);
  await expect(panel.getByRole("status")).toHaveText("1 imported, 0 replaced, 0 skipped.");
  await expect(panel.getByText("Imported Kongoi (kln-nandi.kongoi)")).toBeVisible();

  // Learners hear it on the word page: the player plays the Opus clip.
  const word = (await (await page.request.get(`/api/v1/lexicon/${WORD}`)).json()) as { word: { audio_source?: string; audio_url?: string } };
  expect(word.word.audio_source).toBe("native");
  const clip = await page.request.get(word.word.audio_url!);
  expect((await clip.body()).subarray(0, 4).toString("latin1")).toBe("OggS");
  await page.goto(`/lexicon/${WORD}`);
  const play = page.getByRole("button", { name: "Play Kongoi", exact: true });
  await expect(play).toBeVisible();
  await expect(page.locator("[data-audio]").first()).toBeVisible();
  await play.click();

  // Importing the same zip again changes nothing.
  await page.goto("/admin/audio");
  await panel.getByLabel(/Studio zip/).setInputFiles({ name: "clips.zip", mimeType: "application/zip", buffer: studioZip() });
  await panel.getByRole("button", { name: "Import" }).click();
  await expect(panel.getByRole("status")).toHaveText("0 imported, 0 replaced, 1 skipped.");

  // Clean up: withdrawing the consent deletes the clip (audio.spec and lessons stay unaffected).
  const csrf = (await context.cookies()).find((c) => c.name === "tamka_csrf")?.value ?? "";
  const withdrawn = await page.request.delete("/api/v1/reviewer/voice-consent", { headers: { "X-CSRF-Token": csrf } });
  expect(await withdrawn.json()).toEqual({ deleted_recordings: 1 });
  await context.close();
});
