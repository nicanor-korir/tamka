import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

// jsdom doesn't evaluate media queries, so check the stylesheet itself (e2e checks it live).
const css = readFileSync(resolve(process.cwd(), "app/lesson/[id]/lesson.module.css"), "utf8");
const at = css.indexOf("@media (prefers-reduced-motion: reduce)");
const reduced = at >= 0 ? css.slice(at) : "";

describe("lesson motion (docs/08 → Motion)", () => {
  it("shakes wrong tiles ±6px for 400 ms and fades matched tiles", () => {
    expect(css).toMatch(/\.tile\.shakeA \{\s*animation: shake-a 0\.4s/);
    expect(css).toMatch(/translateX\(-6px\)/);
    expect(css).toMatch(/\.tile\.isMatched \{[^}]*animation: fade-out/);
  });

  it("turns shake, fade and the sheet slide off under prefers-reduced-motion", () => {
    expect(reduced).not.toBe("");
    const block = reduced.slice(0, reduced.indexOf("}\n}") + 3);
    for (const sel of [".tile.shakeA", ".tile.shakeB", ".tile.isMatched", ".sheet"]) expect(block).toContain(sel);
    expect(block).toMatch(/animation: none/);
  });
});
