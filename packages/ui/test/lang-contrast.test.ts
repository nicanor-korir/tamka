/**
 * The unit banner fills with a language colour and puts surface-raised text on it (docs/08 →
 * Unit banner). Every lang-* token must keep WCAG AA contrast (≥ 4.5:1) against surface-raised
 * in both themes, so a token change that would break the banner fails here.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const css = readFileSync(resolve(__dirname, "../tamka.css"), "utf8");
const LANGS = ["english", "swahili", "sheng", "kikuyu", "nandi"] as const;

function themeTokens(selector: string): Record<string, string> {
  const start = css.indexOf(`${selector}{`);
  if (start < 0) throw new Error(`theme block ${selector} not found`);
  const body = css.slice(start + selector.length + 1, css.indexOf("}", start));
  const tokens: Record<string, string> = {};
  for (const [, name, value] of body.matchAll(/(--[a-z0-9-]+):\s*([^;]+);/g)) {
    if (name && value) tokens[name] = value.trim();
  }
  return tokens;
}

function luminance(hex: string): number {
  const channel = (i: number) => parseInt(hex.replace("#", "").slice(i, i + 2), 16) / 255;
  const lin = (c: number) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  return 0.2126 * lin(channel(0)) + 0.7152 * lin(channel(2)) + 0.0722 * lin(channel(4));
}

export function contrast(a: string, b: string): number {
  const la = luminance(a);
  const lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

const THEMES = {
  light: themeTokens(':root,[data-theme="light"]'),
  dark: themeTokens('[data-theme="dark"]'),
};

describe("unit banner: lang-* background with surface-raised text", () => {
  it("computes contrast like WCAG", () => {
    expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 5);
    expect(contrast("#ffffff", "#ffffff")).toBeCloseTo(1, 5);
  });

  for (const [theme, tokens] of Object.entries(THEMES)) {
    for (const lang of LANGS) {
      it(`${theme}: lang-${lang} vs surface-raised is at least 4.5:1`, () => {
        const bg = tokens[`--lang-${lang}`] ?? "";
        const fg = tokens["--surface-raised"] ?? "";
        expect(bg, `--lang-${lang} in ${theme}`).toMatch(/^#[0-9a-f]{6}$/i);
        expect(fg).toMatch(/^#[0-9a-f]{6}$/i);
        expect(contrast(bg, fg)).toBeGreaterThanOrEqual(4.5);
      });
    }
  }
});
