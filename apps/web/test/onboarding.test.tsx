import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Onboarding } from "@/app/start/Onboarding";
import { FALLBACK_LANGUAGES } from "@/lib/languages";
import { canContinue, enrolmentPayload, initialState, reducer } from "@/lib/onboarding";

const router = { push: vi.fn(), replace: vi.fn(), back: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

describe("onboarding steps", () => {
  it("needs a language, then a goal; minutes default to 10 and level to new", () => {
    let s = initialState();
    expect(s).toMatchObject({ step: 1, lang: null, goal: null, dailyMin: 10, level: "new" });
    expect(canContinue(s)).toBe(false);
    expect(reducer(s, { type: "next" }).step).toBe(1);

    s = reducer(s, { type: "lang", lang: "kln-nandi" });
    expect(canContinue(s)).toBe(true);
    s = reducer(s, { type: "next" });
    expect(s.step).toBe(2);
    expect(canContinue(s)).toBe(false);
    expect(reducer(s, { type: "next" }).step).toBe(2);

    s = reducer(reducer(s, { type: "goal", goal: "family" }), { type: "minutes", dailyMin: 20 });
    s = reducer(s, { type: "next" });
    expect(s.step).toBe(3);
    expect(canContinue(s)).toBe(true);
    expect(reducer(s, { type: "next" }).step).toBe(3);
    expect(reducer(s, { type: "back" }).step).toBe(2);
    expect(reducer(initialState(), { type: "back" }).step).toBe(1);
  });

  it("builds the POST /enrolments payload with the time zone", () => {
    const s = { step: 3 as const, lang: "sw", goal: "culture" as const, dailyMin: 5 as const, level: "some" as const };
    expect(enrolmentPayload(s, "Africa/Nairobi")).toEqual({ lang: "sw", goal: "culture", daily_min: 5, level: "some", timezone: "Africa/Nairobi" });
    expect(enrolmentPayload(s, undefined)).toEqual({ lang: "sw", goal: "culture", daily_min: 5, level: "some" });
    expect(() => enrolmentPayload(initialState("sw"), undefined)).toThrow();
  });

  it("preselects a language passed from the landing page", () => {
    expect(initialState("ki").lang).toBe("ki");
  });
});

const requests: Array<{ url: string; method: string; body: unknown; headers: Record<string, string> }> = [];
let enrolStatus = 200;

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  requests.length = 0;
  enrolStatus = 200;
  router.push.mockReset();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      requests.push({ url, method: init.method ?? "GET", body: init.body ? JSON.parse(String(init.body)) : null, headers: (init.headers ?? {}) as Record<string, string> });
      if (url === "/api/v1/enrolments") {
        return enrolStatus === 200
          ? new Response(JSON.stringify({ enrolment: {} }), { status: 200 })
          : new Response(JSON.stringify({ error: { code: "internal_error", message: "x" } }), { status: enrolStatus });
      }
      if (url === "/api/v1/courses/sw/path") {
        return new Response(
          JSON.stringify({
            units: [{ id: "sw.u01", title: "Greetings", subtitle: null, lessons: [{ id: "sw.u01.l01", title: "Saying hello", state: "current", est_minutes: 5 }] }],
            stats: { streak_days: 0, xp_week: 0, reviews_due: 0, practised_today: false, minutes_today: 0, goal_met_today: false, daily_min: 15 },
          }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 404 });
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.cookie = "tamka_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

const button = (name: string | RegExp) => screen.getByRole("button", { name });

describe("<Onboarding>", () => {
  it("walks the three steps and starts the first lesson", async () => {
    const { container } = render(<Onboarding languages={FALLBACK_LANGUAGES} />);
    expect(screen.getByRole("progressbar", { name: "Setup progress" }).getAttribute("aria-valuenow")).toBe("1");
    expect(screen.getByRole("link", { name: "Back to home" }).getAttribute("href")).toBe("/");

    // Step 1: Continue is disabled until a language is picked; coming-soon languages aren't buttons.
    expect((button("Continue") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole("button", { name: /Sheng/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Kenyan English/ })).toBeNull();
    // Gĩkũyũ is coming soon until native reviewers check it; its card asks speakers to help.
    expect(screen.queryByRole("button", { name: /Gĩkũyũ/ })).toBeNull();
    expect(screen.getAllByText("Coming soon")).toHaveLength(3);
    expect(screen.queryByText("“Wĩ mwega?”")).toBeNull();
    expect(screen.getByRole("link", { name: "Speak Gĩkũyũ? Help us build it" }).getAttribute("href")).toBe("/reviewers/join?lang=ki");
    expect(screen.getAllByRole("link").map((a) => a.textContent)).not.toContain("Speak Sheng? Help us build it");
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);

    fireEvent.click(button(/Kiswahili/));
    expect(button(/Kiswahili/).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByText("Learning Kiswahili")).toBeTruthy();
    fireEvent.click(button("Continue"));

    // Step 2: goal required; minutes default to 10.
    const h2 = screen.getByRole("heading", { level: 1, name: "Why are you learning Kiswahili?" });
    expect(document.activeElement).toBe(h2);
    expect((button("Continue") as HTMLButtonElement).disabled).toBe(true);
    expect(button("10 min").getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(button(/Travel/));
    fireEvent.click(button("15 min"));
    expect(button("10 min").getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(button("Continue"));

    // Step 3: "I'm new" is preselected, so Start is ready.
    screen.getByRole("heading", { level: 1, name: "How much Kiswahili do you know?" });
    expect(button(/I’m new/).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByText("Native-verified")).toBeTruthy();
    await act(async () => {
      fireEvent.click(button("Start first lesson"));
    });

    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/lesson/sw.u01.l01"));
    const enrol = requests.find((r) => r.url === "/api/v1/enrolments")!;
    expect(enrol.method).toBe("POST");
    expect(enrol.headers["X-CSRF-Token"]).toBe("tok123");
    expect(enrol.body).toMatchObject({ lang: "sw", goal: "travel", daily_min: 15, level: "new" });
    expect(typeof (enrol.body as { timezone?: unknown }).timezone).toBe("string");
    expect(requests.map((r) => r.url)).toEqual(["/api/v1/enrolments", "/api/v1/courses/sw/path"]);
  });

  it("starts a guest session first when there is none", async () => {
    document.cookie = "tamka_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
    vi.mocked(fetch).mockImplementationOnce(async (url) => {
      requests.push({ url: String(url), method: "POST", body: null, headers: {} });
      document.cookie = "tamka_csrf=fresh";
      return new Response(JSON.stringify({ guest_id: "g" }), { status: 200 });
    });
    render(<Onboarding languages={FALLBACK_LANGUAGES} initialLang="sw" />);
    expect((button("Continue") as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(button("Continue"));
    fireEvent.click(button(/Family & heritage/));
    fireEvent.click(button("Continue"));
    await act(async () => {
      fireEvent.click(button("Start first lesson"));
    });
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/lesson/sw.u01.l01"));
    expect(requests[0]!.url).toBe("/api/v1/session/guest");
    expect(requests[1]!.headers["X-CSRF-Token"]).toBe("fresh");
  });

  it("shows an error and stays put when enrolling fails, and Back returns a step", async () => {
    enrolStatus = 500;
    render(<Onboarding languages={FALLBACK_LANGUAGES} initialLang="sw" />);
    fireEvent.click(button("Continue"));
    fireEvent.click(button(/Work/));
    fireEvent.click(button("Continue"));
    await act(async () => {
      fireEvent.click(button("Start first lesson"));
    });
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("We couldn't start your course"));
    expect(router.push).not.toHaveBeenCalled();
    fireEvent.click(button("Back"));
    expect(screen.getByRole("heading", { level: 1, name: "Why are you learning Kiswahili?" })).toBeTruthy();
    expect(button(/Work/).getAttribute("aria-pressed")).toBe("true");
  });
});
