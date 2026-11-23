import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, describe, expect, it } from "vitest";
import { ThemeToggle } from "@/components/ThemeToggle";
import { THEME_STORAGE_KEY } from "@/components/theme";
import StyleguidePage from "@/app/styleguide/page";

afterEach(() => {
  cleanup();
  document.documentElement.removeAttribute("data-theme");
  localStorage.clear();
});

describe("/styleguide", () => {
  it("renders both theme panels", () => {
    render(<StyleguidePage />);
    expect(screen.getByRole("heading", { level: 1, name: "Styleguide" })).toBeTruthy();
    expect(document.querySelector('[data-theme="light"]')).toBeTruthy();
    expect(document.querySelector('[data-theme="dark"]')).toBeTruthy();
  });

  it("marks target-language text with lang attributes", () => {
    render(<StyleguidePage />);
    for (const [text, lang] of [
      ["Habari yako?", "sw"],
      ["Chamgei", "kln"],
      ["Wĩ mwega?", "ki"],
    ] as const) {
      const terms = [...document.querySelectorAll(".tk-word .term")].filter((el) => el.textContent === text);
      expect(terms.length, text).toBe(2);
      for (const el of terms) expect(el.getAttribute("lang")).toBe(lang);
    }
  });

  // jsdom has no layout or computed colours, so color-contrast is checked by the Playwright e2e test.
  it("has no axe violations (structure, names, roles)", async () => {
    const { container } = render(<StyleguidePage />);
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
    // A full-page axe scan in jsdom takes several seconds when the whole suite runs in parallel.
  }, 30_000);
});

describe("ThemeToggle", () => {
  it("overrides data-theme on <html> and remembers it", () => {
    document.documentElement.setAttribute("data-theme", "light");
    render(<ThemeToggle />);
    const toggle = screen.getByRole("button", { name: "Dark theme" });
    expect(toggle.getAttribute("aria-pressed")).toBe("false");
    act(() => {
      fireEvent.click(toggle);
    });
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
  });
});
