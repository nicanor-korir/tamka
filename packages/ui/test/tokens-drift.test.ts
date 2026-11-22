/**
 * Guards packages/ui/tamka.css against drifting from design/tamka.css (the visual source of truth).
 * Every rule, class and declaration in design/tamka.css must exist in the packaged copy with the
 * same value. The packaged copy may only ADD things (the --text-* tokens) and drop the @import.
 */
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const here = dirname(fileURLToPath(import.meta.url));
const designCss = readFileSync(resolve(here, "../../../design/tamka.css"), "utf8");
const uiCss = readFileSync(resolve(here, "../tamka.css"), "utf8");

type Rules = Map<string, Map<string, string>>;

/** Flattens CSS into "context selector" -> {property: value}. Handles one level of @media/@keyframes nesting. */
function parseCss(css: string): Rules {
  const src = css.replace(/\/\*[\s\S]*?\*\//g, "").replace(/@import\s+url\([^)]*\)[^;]*;/g, "");
  const rules: Rules = new Map();
  const walk = (text: string, context: string): void => {
    let i = 0;
    while (i < text.length) {
      const open = text.indexOf("{", i);
      if (open === -1) break;
      const selector = text.slice(i, open).trim().replace(/\s+/g, " ");
      let depth = 1;
      let j = open + 1;
      while (j < text.length && depth > 0) {
        if (text[j] === "{") depth++;
        else if (text[j] === "}") depth--;
        j++;
      }
      const body = text.slice(open + 1, j - 1);
      const key = context ? `${context} ${selector}` : selector;
      if (selector.startsWith("@")) {
        walk(body, key);
      } else {
        const decls = rules.get(key) ?? new Map<string, string>();
        for (const decl of body.split(";")) {
          const colon = decl.indexOf(":");
          if (colon === -1) continue;
          decls.set(decl.slice(0, colon).trim(), decl.slice(colon + 1).trim().replace(/\s+/g, " "));
        }
        rules.set(key, decls);
      }
      i = j;
    }
  };
  walk(src, "");
  return rules;
}

const classesIn = (css: string): Set<string> =>
  new Set(css.replace(/\/\*[\s\S]*?\*\//g, "").match(/\.tk-[a-z0-9-]+/g) ?? []);

const design = parseCss(designCss);
const ui = parseCss(uiCss);

const LIGHT = ':root,[data-theme="light"]';
const DARK = '[data-theme="dark"]';

describe("packages/ui/tamka.css matches design/tamka.css", () => {
  it("parses the design file", () => {
    expect(design.get(LIGHT)?.get("--murram")).toBe("#b8440f");
    expect(design.get(DARK)?.get("--murram")).toBe("#f07a3e");
  });

  it("contains every tk-* class", () => {
    const uiClasses = classesIn(uiCss);
    const missing = [...classesIn(designCss)].filter((c) => !uiClasses.has(c));
    expect(missing).toEqual([]);
  });

  it.each([
    ["light", LIGHT],
    ["dark", DARK],
  ])("has every %s colour token with the same value", (_name, selector) => {
    const want = design.get(selector);
    const got = ui.get(selector);
    expect(want && want.size > 0).toBe(true);
    expect(Object.fromEntries(got ?? [])).toMatchObject(Object.fromEntries(want ?? []));
  });

  it("has every rule and declaration with the same value", () => {
    const diffs: string[] = [];
    for (const [selector, decls] of design) {
      const other = ui.get(selector);
      if (!other) {
        diffs.push(`missing rule: ${selector}`);
        continue;
      }
      for (const [prop, value] of decls) {
        if (other.get(prop) !== value) diffs.push(`${selector} { ${prop}: ${value} } != ${other.get(prop) ?? "(missing)"}`);
      }
    }
    expect(diffs).toEqual([]);
  });

  it("adds the --text-* type tokens and no Google Fonts @import", () => {
    const root = ui.get(":root");
    for (const t of ["display-xl", "display-l", "heading", "title", "target", "body-l", "body", "label", "caption", "data"]) {
      expect(root?.get(`--text-${t}`), `--text-${t}`).toBeTruthy();
    }
    expect(root?.get("--text-target")).toBe("600 24px/34px var(--font-sans)");
    expect(uiCss.replace(/\/\*[\s\S]*?\*\//g, "")).not.toMatch(/@import/);
  });
});
