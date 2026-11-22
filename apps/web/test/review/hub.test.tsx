import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryChart } from "@/app/review/MemoryChart";
import { ReviewHub } from "@/app/review/ReviewHub";
import { buildChart, chartSummary, recallAt } from "@/lib/review/chart";
import { STRENGTH_LABEL, dueWords, estimateMinutes, hubState } from "@/lib/review/summary";
import { NOW, fading, memory, strong, summary, weak } from "./fixtures";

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
});

describe("<ReviewHub>: some due", () => {
  it("shows the API's counts in the hero, nav, list and tiles", () => {
    hub(summary({ due_now: 2, due_tomorrow: 1, due_week: 4 }));
    expect(screen.getByRole("heading", { level: 1, name: "2 words are fading" })).toBeTruthy();
    expect(screen.getByText("A 1-minute review now keeps them from slipping away.")).toBeTruthy();
    const side = screen.getByRole("navigation", { name: "App" });
    const review = within(side).getByRole("link", { name: "Review, 2 due" });
    expect(review.getAttribute("aria-current")).toBe("page");
    expect(within(screen.getByRole("navigation", { name: "Tabs" })).getByRole("link", { name: "Review, 2 due" })).toBeTruthy();
    const list = screen.getByRole("list", { name: "Words due now" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    const tiles = screen.getByText("Tomorrow").closest("dl")!;
    expect(tiles.textContent).toContain("Tomorrow1 word");
    expect(tiles.textContent).toContain("This week4 words");
  });

  it("labels every strength bar in words, with the recall chance for screen readers", () => {
    hub();
    const rows = within(screen.getByRole("list", { name: "Words due now" })).getAllByRole("listitem");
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
    hub(summary({ due_now: 9 }));
    expect(screen.getByText("+ 7 more")).toBeTruthy();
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

  it("has no axe violations (structure, names, roles)", async () => {
    const { container } = hub();
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});

describe("<ReviewHub>: nothing due", () => {
  it("is calm, has no Start review, and no nav count", () => {
    hub(summary({ due_now: 0, due_tomorrow: 2, words: [strong] }), memory({ lexeme: strong.lexeme }));
    expect(screen.getByRole("heading", { level: 1, name: "Nothing to review right now" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: /^Start review/ })).toBeNull();
    expect(screen.getByText("Nothing is due. Nice and steady.")).toBeTruthy();
    expect(within(screen.getByRole("navigation", { name: "App" })).getByRole("link", { name: "Review" })).toBeTruthy();
    expect(screen.getByText("Tomorrow").closest("dl")!.textContent).toContain("2 words");
  });

  it("with no words yet, points to a lesson", () => {
    hub(summary({ due_now: 0, due_week: 0, words: [] }), null);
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
