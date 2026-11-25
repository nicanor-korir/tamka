import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryChart } from "@/app/review/MemoryChart";
import { ReviewHub } from "@/app/review/ReviewHub";
import { buildChart, chartSummary, recallAt } from "@/lib/review/chart";
import { STRENGTH_LABEL, defaultWord, dueBreakdown, dueCopy, dueGroups, dueWords, estimateMinutes, formatInterval, hubState } from "@/lib/review/summary";
import { NOW, fading, learning, learningMemory, memory, relearning, strong, summary, weak } from "./fixtures";

const hub = (s = summary(), m: ReturnType<typeof memory> | null = memory()) =>
  render(<ReviewHub lang="ki" summary={s} memory={m} now={NOW.toISOString()} timeZone="Africa/Nairobi" />);

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url === "/api/v1/lexemes/ki.ni_wega/memory") {
        return new Response(JSON.stringify(memory({ lexeme: weak.lexeme, retrievability: 0.42 })), { status: 200 });
      }
      return new Response(JSON.stringify({ error: { code: "card_not_found", message: "nope" } }), { status: 404 });
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("review summary helpers", () => {
  it("knows the three hub states", () => {
    expect(hubState(summary())).toBe("due");
    expect(hubState(summary({ due_now: 0 }))).toBe("clear");
    expect(hubState(summary({ due_now: 0, words: [] }))).toBe("empty");
  });
  it("lists due words weakest first and estimates minutes from at most 20 items", () => {
    expect(dueWords(summary(), NOW).map((w) => w.lexeme.id)).toEqual([weak.lexeme.id, fading.lexeme.id]);
    expect(estimateMinutes(1)).toBe(1);
    expect(estimateMinutes(18)).toBe(4);
    expect(estimateMinutes(200)).toBe(4);
  });

  it("splits due words into fading (review state) and still learning (learning / relearning)", () => {
    const s = summary({ due_now: 4, due_fading: 2, due_learning: 2, words: [weak, relearning, fading, learning, strong] });
    const groups = dueGroups(s, NOW);
    expect(groups.fading.map((w) => w.lexeme.id)).toEqual([weak.lexeme.id, fading.lexeme.id]);
    expect(groups.learning.map((w) => w.lexeme.id)).toEqual([relearning.lexeme.id, learning.lexeme.id]);
    // The chart opens on the weakest fading word, else the weakest due learning word.
    expect(defaultWord(s, NOW)?.lexeme.id).toBe(weak.lexeme.id);
    expect(defaultWord(summary({ words: [relearning, learning, strong] }), NOW)?.lexeme.id).toBe(relearning.lexeme.id);
  });

  it("header copy: learning only, fading only, both; singular and plural", () => {
    expect(dueCopy({ due_now: 1, due_fading: 0, due_learning: 1 })).toEqual({
      title: "Still learning: practise again",
      breakdown: "1 still learning",
      sub: "1 word needs another go before it sticks. It takes about 1 minute.",
      tone: "learning",
    });
    expect(dueCopy({ due_now: 11, due_fading: 0, due_learning: 11 }).sub).toBe("11 words need another go before they stick. It takes about 3 minutes.");
    expect(dueCopy({ due_now: 1, due_fading: 1, due_learning: 0 })).toEqual({
      title: "1 word is fading",
      breakdown: "1 fading",
      sub: "A 1-minute review now keeps it from slipping away.",
      tone: "fading",
    });
    expect(dueCopy({ due_now: 3, due_fading: 3, due_learning: 0 }).sub).toBe("A 1-minute review now keeps them from slipping away.");
    // Mixed: the headline number is due_now, the same as the nav badge (owner decision 2026-11-23).
    expect(dueCopy({ due_now: 2, due_fading: 1, due_learning: 1 })).toEqual({
      title: "2 words to review",
      breakdown: "1 fading · 1 still learning",
      sub: "A 1-minute review now keeps them from slipping away.",
      tone: "fading",
    });
    expect(dueCopy({ due_now: 9, due_fading: 4, due_learning: 5 }).title).toBe("9 words to review");
  });

  it("breakdown: N fading · M still learning, leaving out a zero part", () => {
    expect(dueBreakdown({ due_fading: 4, due_learning: 5 })).toBe("4 fading · 5 still learning");
    expect(dueBreakdown({ due_fading: 0, due_learning: 2 })).toBe("2 still learning");
    expect(dueBreakdown({ due_fading: 3, due_learning: 0 })).toBe("3 fading");
    expect(dueBreakdown({ due_fading: 0, due_learning: 0 })).toBe("");
  });

  it("formats the next interval", () => {
    expect([1 / 1440, 10 / 1440, 0.5, 1, 2.4, 0.9999].map(formatInterval)).toEqual(["1 minute", "10 minutes", "12 hours", "1 day", "2 days", "1 day"]);
  });
});

describe("<ReviewHub>: some due", () => {
  it("shows the API's counts in the hero, nav, list and tiles", () => {
    hub(summary({ due_now: 2, due_fading: 2, due_tomorrow: 1, due_week: 4 }));
    expect(screen.getByRole("heading", { level: 1, name: "2 words are fading" })).toBeTruthy();
    expect(screen.getByText("2 fading")).toBeTruthy();
    expect(screen.getByText("A 1-minute review now keeps them from slipping away.")).toBeTruthy();
    const side = screen.getByRole("navigation", { name: "App" });
    const review = within(side).getByRole("link", { name: "Review, 2 due" });
    expect(review.getAttribute("aria-current")).toBe("page");
    expect(within(screen.getByRole("navigation", { name: "Tabs" })).getByRole("link", { name: "Review, 2 due" })).toBeTruthy();
    const list = screen.getByRole("list", { name: "Fading (2)" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    const tiles = screen.getByText("Tomorrow").closest("dl")!;
    expect(tiles.textContent).toContain("Tomorrow1 word");
    expect(tiles.textContent).toContain("This week4 words");
  });

  it("labels every strength bar in words, with the recall chance for screen readers", () => {
    hub();
    const rows = within(screen.getByRole("list", { name: "Fading (2)" })).getAllByRole("listitem");
    expect(rows[0]!.textContent).toContain("Nĩ wega");
    expect(rows[0]!.textContent).toContain("Weak, 42% chance you'd recall it");
    expect(rows[1]!.textContent).toContain("Fading, 71% chance you'd recall it");
    expect(rows[0]!.querySelector('[lang="ki"]')?.textContent).toBe("Nĩ wega");
    const bar = rows[0]!.querySelector(".tk-bar");
    expect(bar?.getAttribute("aria-hidden")).toBe("true");
    expect((bar?.firstElementChild as HTMLElement).style.width).toBe("42%");
    expect(STRENGTH_LABEL).toEqual({ strong: "Strong", fading: "Fading", weak: "Weak" });
  });

  it("says how many more are due beyond the list", () => {
    hub(summary({ due_now: 9, due_fading: 9 }));
    expect(screen.getByText("+ 7 more fading")).toBeTruthy();
  });

  it("mode toggle: Mixed by default, Listening changes Start review", () => {
    hub();
    const group = screen.getByRole("group", { name: "Review type" });
    const mixed = within(group).getByRole("button", { name: "Mixed" });
    const listening = within(group).getByRole("button", { name: "Listening" });
    expect(within(group).queryByRole("button", { name: "Speaking" })).toBeNull();
    const start = screen.getByRole("link", { name: /^Start review/ });
    expect(mixed.getAttribute("aria-pressed")).toBe("true");
    expect(start.getAttribute("href")).toBe("/review/session?lang=ki&mode=mixed");
    act(() => void fireEvent.click(listening));
    expect(listening.getAttribute("aria-pressed")).toBe("true");
    expect(mixed.getAttribute("aria-pressed")).toBe("false");
    expect(start.getAttribute("href")).toBe("/review/session?lang=ki&mode=listening");
  });

  it("?mode=listening (from the weakest-skill tip on /progress) preselects Listening", () => {
    render(<ReviewHub lang="ki" summary={summary()} memory={memory()} now={NOW.toISOString()} timeZone="Africa/Nairobi" mode="listening" />);
    const group = screen.getByRole("group", { name: "Review type" });
    expect(within(group).getByRole("button", { name: "Listening" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("link", { name: /^Start review/ }).getAttribute("href")).toBe("/review/session?lang=ki&mode=listening");
  });

  it("has no axe violations (structure, names, roles)", async () => {
    const { container } = hub();
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});

describe("<ReviewHub>: nothing due", () => {
  it("is calm, has no Start review, and no nav count", () => {
    hub(summary({ due_now: 0, due_fading: 0, due_tomorrow: 2, words: [strong] }), memory({ lexeme: strong.lexeme }));
    expect(screen.getByRole("heading", { level: 1, name: "Nothing to review right now" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: /^Start review/ })).toBeNull();
    expect(screen.getByText("Nothing is due. Nice and steady.")).toBeTruthy();
    expect(within(screen.getByRole("navigation", { name: "App" })).getByRole("link", { name: "Review" })).toBeTruthy();
    expect(screen.getByText("Tomorrow").closest("dl")!.textContent).toContain("2 words");
  });

  it("with no words yet, points to a lesson", () => {
    hub(summary({ due_now: 0, due_fading: 0, due_week: 0, words: [] }), null);
    expect(screen.getByRole("heading", { level: 1, name: "Nothing to review yet" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Start a lesson" }).getAttribute("href")).toBe("/learn?lang=ki");
    expect(screen.queryByRole("figure")).toBeNull();
  });
});

describe("Why now? chart", () => {
  it("is a figure with a text summary, the data as a table, and tokens only", () => {
    const { container } = render(<MemoryChart memory={memory()} now={NOW} timeZone="Africa/Nairobi" lang="ki" />);
    const figure = screen.getByRole("figure");
    const img = within(figure).getByRole("img");
    const caption = figure.querySelector("figcaption")!;
    expect(img.getAttribute("aria-labelledby")).toBe(caption.id);
    expect(caption.textContent).toContain("About 71% chance you'd recall it now.");
    expect(caption.textContent).toContain("It reached the 90% target on 21 Nov, so it's due now.");
    expect(caption.textContent).toContain("Practised 2 times, last on 12 Nov.");
    const table = within(figure).getByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(26);
    expect(within(table).getByRole("columnheader", { name: "Chance you'd recall it" })).toBeTruthy();
    // Colours come from CSS classes (tokens), never inline fills or strokes.
    for (const el of container.querySelectorAll("svg *")) {
      expect(el.getAttribute("fill")).toBeNull();
      expect(el.getAttribute("stroke")).toBeNull();
    }
    expect(container.querySelectorAll("circle")).toHaveLength(3); // 2 past reviews + due
  });

  it("splits the curve at now, puts the target line at 90% and labels Today when due", () => {
    const model = buildChart(memory(), NOW, "Africa/Nairobi");
    expect(model.past.startsWith("M")).toBe(true);
    expect(model.future.startsWith("M")).toBe(true);
    expect(model.targetLabel).toBe("90% target");
    expect(model.ticks.find((t) => t.now)?.label).toBe("Now");
    expect(buildChart(memory({ due: NOW.toISOString() }), new Date(NOW.getTime() + 3_600_000)).ticks.find((t) => t.now)?.label).toBe("Today");
    expect(model.targetY).toBeGreaterThan(20);
    expect(model.targetY).toBeLessThan(196);
    expect(recallAt(memory().curve, NOW.getTime() - 20 * 86_400_000)).toBe(1);
  });

  it("says when a word is due later", () => {
    const later = memory({ due: new Date(NOW.getTime() + 5 * 86_400_000).toISOString(), reviews: [] });
    expect(chartSummary(later, NOW, "Africa/Nairobi")).toContain("It reaches the 90% target around 27 Nov, so it's due then. No reviews yet.");
  });

  it("the word picker loads another word's curve", async () => {
    hub();
    expect(screen.getByRole("heading", { level: 2, name: "Why now? Your memory of “Wĩ mwega?”" })).toBeTruthy();
    const select = screen.getByLabelText("Show another word");
    act(() => void fireEvent.change(select, { target: { value: "ki.ni_wega" } }));
    await waitFor(() => expect(screen.getByRole("figure").querySelector("figcaption")!.textContent).toContain("About 42% chance"));
    expect(screen.getByRole("heading", { level: 2, name: "Why now? Your memory of “Nĩ wega”" })).toBeTruthy();
    act(() => void fireEvent.change(select, { target: { value: "ki.tigwo_na_wega" } }));
    await waitFor(() => expect(screen.getByText("Practise this word once and its memory curve shows up here.")).toBeTruthy());
  });
});

describe("<ReviewHub>: still learning vs fading", () => {
  const onlyLearning = () => summary({ due_now: 2, due_fading: 0, due_learning: 2, words: [relearning, learning, strong] });

  it("right after a lesson, learning cards are not 'fading'", () => {
    const { container } = hub(onlyLearning(), learningMemory());
    expect(screen.getByRole("heading", { level: 1, name: "Still learning: practise again" })).toBeTruthy();
    expect(screen.getByText("2 words need another go before they stick. It takes about 1 minute.")).toBeTruthy();
    expect(screen.getByText("2 still learning")).toBeTruthy();
    expect(container.querySelector("section[data-state]")?.getAttribute("data-state")).toBe("learning");
    expect(screen.queryByText(/fading/i)).toBeNull();
    expect(within(screen.getByRole("navigation", { name: "App" })).getByRole("link", { name: "Review, 2 due" })).toBeTruthy();
    expect(screen.getByRole("link", { name: /^Start review/ })).toBeTruthy();
    const rows = within(screen.getByRole("list", { name: "Still learning (2)" })).getAllByRole("listitem");
    expect(rows.map((r) => r.querySelector('[lang="ki"]')?.textContent)).toEqual(["Aca", "Ĩĩ"]);
    expect(rows[0]!.textContent).toContain("Relearning, 55% chance you'd recall it");
    expect(rows[1]!.textContent).toContain("Learning, 100% chance you'd recall it");
    expect(rows[1]!.querySelector(".tk-bar > span")?.getAttribute("data-tone")).toBe("jacaranda");
    expect(screen.queryByRole("list", { name: /^Fading/ })).toBeNull();
  });

  it("one learning word: singular copy", () => {
    hub(summary({ due_now: 1, due_fading: 0, due_learning: 1, words: [learning] }), learningMemory());
    expect(screen.getByText("1 word needs another go before it sticks. It takes about 1 minute.")).toBeTruthy();
  });

  it("one fading word: 'keeps it', not 'keeps them'", () => {
    hub(summary({ due_now: 1, due_fading: 1, due_learning: 0, words: [fading, strong] }));
    expect(screen.getByRole("heading", { level: 1, name: "1 word is fading" })).toBeTruthy();
    expect(screen.getByText("A 1-minute review now keeps it from slipping away.")).toBeTruthy();
  });

  it("both: the headline is the nav's total, the breakdown splits it, each group has its list", async () => {
    const { container } = hub(summary({ due_now: 4, due_fading: 2, due_learning: 2, words: [weak, relearning, fading, learning, strong] }));
    expect(screen.getByRole("heading", { level: 1, name: "4 words to review" })).toBeTruthy();
    expect(screen.getByText("2 fading · 2 still learning")).toBeTruthy();
    expect(screen.getByText("A 1-minute review now keeps them from slipping away.")).toBeTruthy();
    expect(container.querySelector("section[data-state]")?.getAttribute("data-state")).toBe("fading");
    expect(within(screen.getByRole("list", { name: "Fading (2)" })).getAllByRole("listitem")).toHaveLength(2);
    expect(within(screen.getByRole("list", { name: "Still learning (2)" })).getAllByRole("listitem")).toHaveLength(2);
    expect(within(screen.getByRole("navigation", { name: "App" })).getByRole("link", { name: "Review, 4 due" })).toBeTruthy();
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });

  it("counts beyond the list come from the API, per group", () => {
    hub(summary({ due_now: 10, due_fading: 3, due_learning: 7, words: [weak, relearning, fading, learning] }));
    expect(screen.getByText("+ 1 more fading")).toBeTruthy();
    expect(screen.getByText("+ 5 more still learning")).toBeTruthy();
  });
});

describe("Why now? chart for a learning card", () => {
  it("shows the predicted curve dashed and the next interval instead of a fading story", () => {
    const { container } = render(<MemoryChart memory={learningMemory()} now={NOW} timeZone="Africa/Nairobi" lang="ki" />);
    const caption = screen.getByRole("figure").querySelector("figcaption")!.textContent!;
    expect(caption).toContain("Still learning: new words come back after short gaps until they stick.");
    expect(caption).toContain("Practise it again and Tamka predicts the next review in about 2 days, around 24 Nov (the dashed line).");
    expect(caption).toContain("Practised 1 time, last on 22 Nov.");
    expect(caption).not.toContain("target");
    const legend = container.querySelector("ul")!.textContent;
    expect(legend).toContain("After your next practice");
    expect(legend).toContain("Next review");
    expect(within(screen.getByRole("figure")).getAllByRole("table")).toHaveLength(2);
    expect(screen.getByText("Next review after that practice: in about 2 days (24 Nov).")).toBeTruthy();
    for (const el of container.querySelectorAll("svg *")) {
      expect(el.getAttribute("fill")).toBeNull();
      expect(el.getAttribute("stroke")).toBeNull();
    }
  });

  it("the prediction starts at 100% now and ends past the predicted due date", () => {
    const m = learningMemory();
    const model = buildChart(m, NOW, "Africa/Nairobi");
    expect(model.mode).toBe("learning");
    expect(model.future.startsWith("M")).toBe(true);
    const [x0, y0] = model.future.slice(1).split(" L")[0]!.split(" ").map(Number);
    expect(x0).toBe(model.now!.x);
    expect(y0).toBe(20); // top of the plot = 100%
    expect(model.due.x).toBeGreaterThan(model.now!.x);
    expect(model.due.x).toBeLessThan(540);
    expect(model.ticks.find((t) => t.now)?.label).toBe("Now");
    expect(buildChart(memory(), NOW).mode).toBe("fading");
  });

  it("relearning reads as a slip, not as fading", () => {
    const m = learningMemory({ lexeme: relearning.lexeme, state: "relearning", retrievability: 0.55 });
    expect(chartSummary(m, NOW, "Africa/Nairobi")).toMatch(/^Relearning: a word you missed comes back after a short gap\. About 55% chance you'd recall it now\. Practise it again/);
  });
});
