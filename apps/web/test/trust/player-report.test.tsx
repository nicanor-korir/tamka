import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LessonPlayer } from "@/app/lesson/[id]/LessonPlayer";
import { lessonSource } from "@/lib/lesson/source";
import type { PlayerSource } from "@/lib/lesson/source";
import { chooseMeaning, chooseTarget, lesson, result } from "../lesson/fixtures";

const router = { push: vi.fn(), replace: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const reports: Array<Record<string, unknown>> = [];
beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  reports.length = 0;
  vi.stubGlobal(
    "Audio",
    class {
      src = "";
      play() {
        return Promise.resolve();
      }
      pause() {}
    },
  );
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      if (url === "/api/v1/attempts") {
        return new Response(JSON.stringify(result({ verdict: "correct", lexemes: [{ id: "ki.ni_wega", text: "Nĩ wega", gloss_en: "thank you" }] })), { status: 200 });
      }
      if (url === "/api/v1/reports") {
        reports.push(JSON.parse(String(init.body)) as Record<string, unknown>);
        return new Response(JSON.stringify({ report_id: "r1", task_id: "t1" }), { status: 201 });
      }
      return new Response("{}", { status: 404 });
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

async function answerFirst(source: PlayerSource) {
  render(<LessonPlayer source={source} />);
  act(() => void fireEvent.keyDown(window, { key: "2" }));
  await act(async () => void fireEvent.keyDown(window, { key: "Enter" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Continue" })).toBeTruthy());
}

describe("Report a problem from the player (M5-01/04)", () => {
  it("the header badge opens its explainer", async () => {
    render(<LessonPlayer source={lessonSource(lesson([chooseMeaning, chooseTarget]))} />);
    const badge = await screen.findByRole("button", { name: "Native-verified: what does this mean?" });
    act(() => badge.click());
    expect(await screen.findByRole("dialog", { name: "Native-verified" })).toBeTruthy();
    // Escape closes the explainer, not the lesson.
    act(() => void fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("the feedback sheet shows the item's badge and reports it without losing the lesson", async () => {
    await answerFirst(lessonSource(lesson([chooseMeaning, chooseTarget])));
    const sheet = document.querySelector(".tk-feedback") as HTMLElement;
    expect(within(sheet).getByRole("button", { name: "Native-verified: what does this mean?" })).toBeTruthy();
    const report = within(sheet).getByRole("button", { name: "Report a problem" });
    report.focus();
    act(() => report.click());

    const dialog = await screen.findByRole("dialog", { name: "Report a problem" });
    expect(within(dialog).getByText("Nĩ wega").getAttribute("lang")).toBe("ki");
    expect(within(dialog).getByText("= thank you")).toBeTruthy();
    // Number keys pick reasons here, not lesson options; Enter doesn't continue the lesson.
    fireEvent.keyDown(within(dialog).getAllByRole("radio")[0]!, { key: "1" });
    fireEvent.click(within(dialog).getByRole("radio", { name: "Wrong word or meaning" }));
    await act(async () => within(dialog).getByRole("button", { name: "Send report" }).click());
    await waitFor(() => expect(within(dialog).getByText("Thanks — a reviewer will look at it.")).toBeTruthy());
    expect(reports).toEqual([{ item_id: "ki.u01.l01.i02", reason: "wrong_word" }]);

    act(() => within(dialog).getByRole("button", { name: "Done" }).click());
    expect(screen.queryByRole("dialog")).toBeNull();
    // Same item, still in feedback; focus is back on the link that opened the sheet.
    expect(document.querySelector("main")?.getAttribute("data-item-id")).toBe("ki.u01.l01.i02");
    expect(screen.getByRole("button", { name: "Continue" })).toBeTruthy();
    expect(document.activeElement).toBe(within(document.querySelector(".tk-feedback") as HTMLElement).getByRole("button", { name: "Report a problem" }));
    act(() => screen.getByRole("button", { name: "Continue" }).click());
    expect(document.querySelector("main")?.getAttribute("data-item-id")).toBe("ki.u01.l01.i03");
  });

  it("works in review sessions too", async () => {
    const source: PlayerSource = { kind: "review", lang: "ki", mode: "mixed", payload: { items: [chooseMeaning], review_session_id: "rs1" } };
    await answerFirst(source);
    expect(within(document.querySelector(".tk-feedback") as HTMLElement).getByRole("button", { name: "Report a problem" })).toBeTruthy();
  });
});
