import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LessonPlayer } from "@/app/lesson/[id]/LessonPlayer";
import type { PlayerSource } from "@/lib/lesson/source";
import type { AttemptResult, ItemDTO } from "@/lib/lesson/types";
import type { ReviewCompleteResult } from "@/lib/review/types";
import { chooseMeaning, chooseTarget, result } from "../lesson/fixtures";

const router = { push: vi.fn(), replace: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

let grade: () => AttemptResult;
let completed: ReviewCompleteResult;
const calls: Array<{ url: string; body: Record<string, unknown> }> = [];

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  calls.length = 0;
  router.push.mockReset();
  router.replace.mockReset();
  grade = () => result();
  completed = { reviewed: 2, accuracy: 0.5, duration_ms: 65_000, due_now: 0 };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
      calls.push({ url, body });
      if (url === "/api/v1/attempts") return new Response(JSON.stringify(grade()), { status: 200 });
      if (url === "/api/v1/reviews/complete") return new Response(JSON.stringify(completed), { status: 200 });
      if (url.endsWith("/complete")) return new Response(JSON.stringify({ xp: 12, accuracy: 1, duration_ms: 1000, new_words: [], streak: null }), { status: 200 });
      return new Response(JSON.stringify({ error: { code: "not_found", message: "nope" } }), { status: 404 });
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

const key = (k: string) => act(() => void fireEvent.keyDown(window, { key: k }));
const status = () => screen.getByRole("status");

const review = (items: ItemDTO[]): PlayerSource => ({ kind: "review", lang: "ki", mode: "mixed", payload: { items, review_session_id: "review-token-ki" } });

async function answer(verdict: AttemptResult["verdict"] = "correct") {
  grade = () => result({ verdict, correct_answer: "Thank you" });
  key("1");
  key("Enter");
  await waitFor(() => expect(status()).toBeTruthy());
  key("Enter");
}

describe("LessonPlayer with a review source (M4-02)", () => {
  it("answers with context review, posts /reviews/complete and shows the review-done state", async () => {
    render(<LessonPlayer source={review([chooseMeaning, chooseTarget])} />);
    expect(screen.getByText("Gĩkũyũ · Review")).toBeTruthy();
    expect(screen.getByRole("progressbar", { name: "Review progress" })).toBeTruthy();
    await answer();
    await answer();

    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "Review done" })).toBeTruthy());
    const attempts = calls.filter((c) => c.url === "/api/v1/attempts");
    expect(attempts.map((a) => a.body.context)).toEqual(["review", "review"]);
    const done = calls.find((c) => c.url === "/api/v1/reviews/complete")!;
    expect(Object.keys(done.body).sort()).toEqual(["duration_ms", "review_session_id"]);
    expect(done.body.review_session_id).toBe("review-token-ki");
    expect(calls.some((c) => c.url.includes("/lessons/"))).toBe(false);
    expect(router.replace).not.toHaveBeenCalled();

    expect(screen.getByText("Reviewed").nextElementSibling?.textContent).toBe("2");
    expect(screen.getByText("Accuracy").nextElementSibling?.textContent).toBe("50%");
    expect(screen.getByText("Time").nextElementSibling?.textContent).toBe("1:05");
    expect(screen.getByText("Nothing else is due. Your words are safe for now.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Continue" }).getAttribute("href")).toBe("/review?lang=ki");
  });

  it("says how many are still due", async () => {
    completed = { reviewed: 1, accuracy: 1, duration_ms: 5000, due_now: 3 };
    render(<LessonPlayer source={review([chooseTarget])} />);
    await answer();
    await waitFor(() => expect(screen.getByText("3 words still due. You can review them now or later today.")).toBeTruthy());
  });

  it("keeps the lesson re-queue rule: a wrong item comes back once", async () => {
    render(<LessonPlayer source={review([chooseMeaning, chooseTarget])} />);
    grade = () => result({ verdict: "incorrect", correct_answer: "Thank you" });
    key("1");
    key("Enter");
    await waitFor(() => expect(status().textContent).toContain("It'll come back later in this review."));
    key("Enter");
    await answer();
    await answer();
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "Review done" })).toBeTruthy());
    expect(calls.filter((c) => c.url === "/api/v1/attempts").map((c) => c.body.item_id)).toEqual([chooseMeaning.id, chooseTarget.id, chooseMeaning.id]);
  });

  it("an empty session says so and goes back to /review", () => {
    render(<LessonPlayer source={review([])} />);
    expect(screen.getByRole("heading", { level: 1, name: "Nothing to review right now" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Back to reviews" }).getAttribute("href")).toBe("/review?lang=ki");
    expect(calls).toHaveLength(0);
  });

  it("quitting a review goes back to the hub", async () => {
    render(<LessonPlayer source={review([chooseMeaning])} />);
    fireEvent.click(screen.getByRole("button", { name: "Quit review" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Quit this review?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Quit review" }));
    expect(router.push).toHaveBeenCalledWith("/review?lang=ki");
  });
});

describe("LessonPlayer with a lesson source is unchanged", () => {
  it("answers with context lesson and never calls /reviews/complete", async () => {
    render(<LessonPlayer source={{ kind: "lesson", payload: { lesson: { id: "ki.u01.l01", unit_id: "ki.u01", lang: "ki", position: 1, title: "Saying hello", est_minutes: 5 }, items: [chooseTarget], lesson_session_id: "s" } }} />);
    await answer();
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/lesson/ki.u01.l01/done"));
    expect(calls.find((c) => c.url === "/api/v1/attempts")?.body.context).toBe("lesson");
    expect(calls.some((c) => c.url === "/api/v1/reviews/complete")).toBe(false);
  });
});
