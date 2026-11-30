// L-02: writes app/favicon.ico (16 and 32 px PNGs in one ICO) for browsers that skip icon.svg.
//
//   node scripts/make-favicon.mjs            (from apps/web; reproducible, no extra tooling)
//
// Draws the same tile as lib/brand-images.tsx → appIcon with next/og, so the only inputs are the
// colour and mark below (kept equal to lib/brand.ts; test/brand.test.ts checks the file exists).
import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { ImageResponse } from "next/og.js";
import { createElement as h } from "react";

const MURRAM = "#b8440f"; // token murram (light)
const ON_MURRAM = "#ffffff"; // token on-murram (light)
const BARS = [
  [3, 9, 4, 8],
  [10, 5, 4, 14],
  [17, 2, 4, 20],
];

async function png(size) {
  const mark = Math.round(size * 0.72);
  const el = h(
    "div",
    { style: { width: "100%", height: "100%", display: "flex", alignItems: "center", justifyContent: "center", background: MURRAM, borderRadius: Math.round(size * 0.22) } },
    h("svg", { width: mark, height: mark, viewBox: "0 0 24 24" }, ...BARS.map(([x, y, width, height]) => h("rect", { key: x, x, y, width, height, rx: 2, fill: ON_MURRAM }))),
  );
  return Buffer.from(await new ImageResponse(el, { width: size, height: size }).arrayBuffer());
}

/** An ICO whose entries are PNGs (supported by every browser that reads favicon.ico). */
function ico(images) {
  const header = Buffer.alloc(6);
  header.writeUInt16LE(0, 0);
  header.writeUInt16LE(1, 2);
  header.writeUInt16LE(images.length, 4);
  const dir = Buffer.alloc(16 * images.length);
  let offset = 6 + dir.length;
  images.forEach(({ size, data }, i) => {
    const o = i * 16;
    dir.writeUInt8(size >= 256 ? 0 : size, o);
    dir.writeUInt8(size >= 256 ? 0 : size, o + 1);
    dir.writeUInt8(0, o + 2);
    dir.writeUInt8(0, o + 3);
    dir.writeUInt16LE(1, o + 4);
    dir.writeUInt16LE(32, o + 6);
    dir.writeUInt32LE(data.length, o + 8);
    dir.writeUInt32LE(offset, o + 12);
    offset += data.length;
  });
  return Buffer.concat([header, dir, ...images.map((im) => im.data)]);
}

const sizes = [16, 32];
const images = [];
for (const size of sizes) images.push({ size, data: await png(size) });
const out = fileURLToPath(new URL("../app/favicon.ico", import.meta.url));
writeFileSync(out, ico(images));
console.log(`wrote ${out} (${sizes.join(", ")} px)`);
