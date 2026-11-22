import { cleanup, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, describe, expect, it } from "vitest";
import { LessonDone } from "@/app/lesson/[id]/done/LessonDone";
import { saveResult } from "@/lib/lesson/result";

afterEach(() => {
  cleanup();
  sessionStorage.clear();
});

const now = new Date(2026, 10, 22, 12, 0);

function store(lang: string) {
  saveResult({
    lessonId: `${lang}.u01.l01`,
    lang,
    title: "Saying hello",
    result: {
      xp: 24,
      accuracy: 0.92,
      duration_ms: 340_000,
      new_words: [
        { lexeme: { id: "ki.ni_wega", text: "Nĩ wega", gloss_en: "thank you" }, next_review_at: new Date(2026, 10, 25, 9).toISOString() },
        { lexeme: { id: "ki.wi_mwega", text: "Wĩ mwega?", gloss_en: "are you well?" }, next_review_at: new Date(2026, 10, 23, 9).toISOString() },
      ],
      streak: null,
    },
  });
}

describe("LessonDone", () => {
  it("shows the API's XP, accuracy, time and new words with their next review", async () => {
    store("ki");
    const { container } = render(<LessonDone lessonId="ki.u01.l01" now={now} />);
    const heading = screen.getByRole("heading", { level: 1, name: "Wega mũno!" });
    expect(heading.getAttribute("lang")).toBe("ki");
    expect(screen.getByText("Lesson complete: Saying hello")).toBeTruthy();
    expect(screen.getByText("+24")).toBeTruthy();
    expect(screen.getByText("92%")).toBeTruthy();
    expect(screen.getByText("5:40")).toBeTruthy();
    expect(screen.getByText("Nĩ wega").getAttribute("lang")).toBe("ki");
    expect(screen.getByText("in 3 days")).toBeTruthy();
    expect(screen.getByText("tomorrow")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Continue" }).getAttribute("href")).toBe("/learn?lang=ki");
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });

  it("uses plain English for languages without a verified celebration phrase", () => {
    store("sw");
    render(<LessonDone lessonId="sw.u01.l01" now={now} />);
    expect(screen.getByRole("heading", { level: 1, name: "Lesson complete" })).toBeTruthy();
    expect(screen.queryByText("Wega mũno!")).toBeNull();
  });

  it("explains when there is nothing to show", () => {
    render(<LessonDone lessonId="sw.u01.l01" />);
    expect(screen.getByRole("heading", { level: 1, name: "No results to show" })).toBeTruthy();
  });
});
