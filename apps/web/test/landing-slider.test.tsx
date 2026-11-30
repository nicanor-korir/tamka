/**
 * L-01: the landing's try-it slider (app/HeroSlider.tsx, lib/landing/slider.ts). Fake timers drive
 * the 5 s auto-advance and the beat after a finished question. e2e: e2e/design.spec.ts.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HeroSlider, type HeroSlide } from "@/app/HeroSlider";
import type { Demo } from "@/lib/landing/demo";
import { AUTO_ADVANCE_MS, FINISHED_BEAT_MS, nextUnfinished } from "@/lib/landing/slider";

const SW: Demo = {
  item: { id: "sw.u01.l01.i01", revision: 1, type: "choose_meaning", text: "Habari yako?", options: ["Thank you", "How are you?", "Goodbye", "Welcome"], correct: 1, trust: "verified", origin: "ai_assisted" },
  lesson: { id: "sw.u01.l01", title: "Saying hello", unit_title: "Greetings", lang: "sw", lang_name: "Kiswahili", est_minutes: 5 },
};
const NANDI: Demo = {
  item: { id: "kln-nandi.u01.l01.i01", revision: 1, type: "choose_meaning", text: "Chamgei", options: ["Bye bye", "How are you doing?", "Hello"], correct: 2, trust: "verified", origin: "person" },
  lesson: { id: "kln-nandi.u01.l01", title: "Saying hello", unit_title: "Greetings", lang: "kln-nandi", lang_name: "Nandi", est_minutes: 3 },
};
const SLIDES: HeroSlide[] = [
  { demo: SW, lang: "sw", color: {} },
  { demo: NANDI, lang: "kln", color: {} },
];

let reduce = false;
beforeEach(() => {
  reduce = false;
  vi.useFakeTimers();
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: reduce && q.includes("reduced-motion"), addEventListener() {}, removeEventListener() {} }));
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  document.documentElement.removeAttribute("data-motion");
});

const shown = () => document.querySelector('[aria-roledescription="slide"]:not([aria-hidden])')?.getAttribute("data-lang");
const slidesBox = () => document.querySelector('[aria-roledescription="slide"]')!.parentElement!;
const wait = (ms: number) => act(() => vi.advanceTimersByTime(ms));
const sample = () => screen.getByRole("region", { name: "Sample lesson" });

function answerAndCheck() {
  const answers = within(sample()).getByRole("group", { name: "Answers" });
  const first = within(answers).getAllByRole("button")[0]!;
  fireEvent.pointerDown(first);
  fireEvent.click(first);
  const check = within(sample()).getByRole("button", { name: "Check" });
  fireEvent.pointerDown(check);
  act(() => check.click());
}

describe("nextUnfinished", () => {
  it("is the next slide not yet finished, wrapping, or null", () => {
    expect(nextUnfinished(0, 2, new Set([0]))).toBe(1);
    expect(nextUnfinished(1, 2, new Set([1]))).toBe(0);
    expect(nextUnfinished(1, 2, new Set([0, 1]))).toBeNull();
    expect(nextUnfinished(0, 3, new Set([0, 1]))).toBe(2);
    expect(nextUnfinished(0, 1, new Set([0]))).toBeNull();
  });
});

describe("HeroSlider", () => {
  it("auto-advances every 5 s, wrapping, with aria-live off while rotating", () => {
    render(<HeroSlider slides={SLIDES} />);
    expect(shown()).toBe("sw");
    expect(slidesBox().getAttribute("aria-live")).toBe("off");
    wait(AUTO_ADVANCE_MS - 100);
    expect(shown()).toBe("sw");
    wait(100);
    expect(shown()).toBe("kln-nandi");
    expect(screen.getByText("Nandi · Greetings · try it")).toBeTruthy();
    wait(AUTO_ADVANCE_MS);
    expect(shown()).toBe("sw");
    // The hidden slide is inert and out of the accessibility tree.
    const hidden = document.querySelector('[aria-roledescription="slide"][aria-hidden="true"]')!;
    expect(hidden.hasAttribute("inert")).toBe(true);
  });

  for (const [name, act_] of [
    ["hover", (el: Element) => fireEvent.pointerEnter(el)],
    ["focus", (el: Element) => fireEvent.focus(el)],
    ["a tap", (el: Element) => fireEvent.pointerDown(el)],
    ["a key", (el: Element) => fireEvent.keyDown(el, { key: "2" })],
  ] as const) {
    it(`stops for good on ${name} in the card`, () => {
      render(<HeroSlider slides={SLIDES} />);
      wait(AUTO_ADVANCE_MS - 1000);
      act_(within(sample()).getAllByRole("button")[0]!);
      wait(AUTO_ADVANCE_MS * 4);
      expect(shown()).toBe("sw");
      expect(slidesBox().getAttribute("aria-live")).toBe("polite");
      expect(screen.getByRole("button", { name: "Play slides" })).toBeTruthy();
    });
  }

  it("Pause and Play control the rotation", () => {
    render(<HeroSlider slides={SLIDES} />);
    fireEvent.click(screen.getByRole("button", { name: "Pause slides" }));
    wait(AUTO_ADVANCE_MS * 2);
    expect(shown()).toBe("sw");
    fireEvent.click(screen.getByRole("button", { name: "Play slides" }));
    wait(AUTO_ADVANCE_MS);
    expect(shown()).toBe("kln-nandi");
  });

  it("the language buttons jump to a slide and stop rotation", () => {
    render(<HeroSlider slides={SLIDES} />);
    const picker = screen.getByRole("group", { name: "Sample language" });
    fireEvent.click(within(picker).getByRole("button", { name: "Nandi" }));
    expect(shown()).toBe("kln-nandi");
    expect(within(picker).getByRole("button", { name: "Nandi" }).getAttribute("aria-current")).toBe("true");
    expect(within(picker).getByRole("button", { name: "Kiswahili" }).hasAttribute("aria-current")).toBe(false);
    wait(AUTO_ADVANCE_MS * 2);
    expect(shown()).toBe("kln-nandi");
    expect(within(sample()).getByRole("link", { name: "Try the whole lesson · 3 min" }).getAttribute("href")).toBe("/lesson/kln-nandi.u01.l01");
  });

  it("after Check, moves to the next language after a beat; focus follows; the last one stays", () => {
    render(<HeroSlider slides={SLIDES} />);
    answerAndCheck();
    within(sample()).getByRole("status");
    const action = within(sample()).getByRole("button", { name: /^(Again|Try again)$/ });
    action.focus();
    wait(FINISHED_BEAT_MS - 100);
    expect(shown()).toBe("sw");
    wait(100);
    expect(shown()).toBe("kln-nandi");
    expect(document.activeElement?.getAttribute("data-lang")).toBe("kln-nandi");
    answerAndCheck();
    wait(FINISHED_BEAT_MS + AUTO_ADVANCE_MS * 2);
    expect(shown()).toBe("kln-nandi");
  });

  it("a tap during the beat (e.g. Try again) cancels the move", () => {
    render(<HeroSlider slides={SLIDES} />);
    answerAndCheck();
    const action = within(sample()).getByRole("button", { name: /^(Again|Try again)$/ });
    fireEvent.pointerDown(action);
    fireEvent.click(action);
    wait(FINISHED_BEAT_MS * 4);
    expect(shown()).toBe("sw");
  });

  for (const how of ["prefers-reduced-motion", "Settings → Reduce motion"] as const) {
    it(`never moves by itself under reduced motion (${how})`, () => {
      if (how === "prefers-reduced-motion") reduce = true;
      else document.documentElement.setAttribute("data-motion", "reduce");
      render(<HeroSlider slides={SLIDES} />);
      expect(slidesBox().getAttribute("aria-live")).toBe("polite");
      wait(AUTO_ADVANCE_MS * 3);
      expect(shown()).toBe("sw");
      answerAndCheck();
      wait(FINISHED_BEAT_MS * 3);
      expect(shown()).toBe("sw");
      // The buttons still switch slides (an instant swap; CSS drops the slide motion).
      fireEvent.click(screen.getByRole("button", { name: "Nandi" }));
      expect(shown()).toBe("kln-nandi");
    });
  }

  it("CSS: no sideways slide and no Pause/Play under reduced motion, both ways (jsdom skips media queries)", () => {
    const css = readFileSync(resolve(process.cwd(), "app/landing.module.css"), "utf8");
    const at = css.indexOf("@media (prefers-reduced-motion: reduce) {\n  .slide");
    expect(at).toBeGreaterThan(0);
    const block = css.slice(at, css.indexOf("\n}\n", at));
    expect(block).toMatch(/\.slide\[aria-hidden="true"\],\n\s*\.slide\[data-side="before"\] \{\n\s*transform: none;/);
    expect(block).toMatch(/\.rotation \{\n\s*display: none;/);
    expect(css).toMatch(/:root\[data-motion="reduce"\] \.rotation \{\n\s*display: none;/);
  });

  it("a single language is just the card, no carousel", () => {
    render(<HeroSlider slides={[SLIDES[0]!]} />);
    expect(screen.queryByRole("region", { name: "Try a sample question" })).toBeNull();
    expect(sample()).toBeTruthy();
    wait(AUTO_ADVANCE_MS * 2);
    expect(screen.getByText("Habari yako?", { selector: "p" })).toBeTruthy();
  });
});
