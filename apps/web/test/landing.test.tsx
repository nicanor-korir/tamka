/**
 * Unit-level mirror of the landing e2e (e2e/journey.spec.ts, e2e/landing.spec.ts). Testing
 * Library's getBy* throw when more than one element matches, like Playwright's strict mode, so an
 * ambiguous locator fails here before CI.
 */
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { availability, listOf, type Language } from "@/lib/languages";
import { gradeDemo, type Demo } from "@/lib/landing/demo";

/** content/languages.json as GET /v1/languages serves it. */
const LANGUAGES: Language[] = [
  { code: "sw", name: "Kiswahili", status: "core", color_token: "lang-swahili" },
  { code: "kln-nandi", name: "Nandi", status: "beta", color_token: "lang-nandi" },
  { code: "ki", name: "Gĩkũyũ", status: "coming_soon", color_token: "lang-kikuyu" },
  { code: "sheng", name: "Sheng", status: "coming_soon", color_token: "lang-sheng" },
  { code: "en-KE", name: "Kenyan English", status: "coming_soon", color_token: "lang-english" },
];

/** sw.u01.l01.i01 in content/ (verified), options as the API might shuffle them. */
const DEMO: Demo = {
  item: {
    id: "sw.u01.l01.i01",
    revision: 1,
    type: "choose_meaning",
    text: "Habari yako?",
    options: ["Thank you", "How are you?", "Goodbye", "Welcome"],
    correct: 1,
    trust: "verified",
    origin: "ai_assisted",
    checked_by: { count: 1, lang: "sw", lang_name: "Kiswahili" },
  },
  lesson: { id: "sw.u01.l01", title: "Saying hello", unit_title: "Greetings", lang: "sw", lang_name: "Kiswahili", est_minutes: 5 },
};

/** kln-nandi.u01.l01.i01 in content/ (verified, owner-reviewed), options as the API shuffles them. */
const NANDI_DEMO: Demo = {
  item: {
    id: "kln-nandi.u01.l01.i01",
    revision: 1,
    type: "choose_meaning",
    text: "Chamgei",
    options: ["Goodbye", "How are you doing?", "Hello"],
    correct: 2,
    explanation: "Chamgei is the everyday hello.",
    trust: "verified",
    origin: "person",
    checked_by: { count: 1, lang: "kln-nandi", lang_name: "Nandi" },
  },
  lesson: { id: "kln-nandi.u01.l01", title: "Saying hello", unit_title: "Greetings", lang: "kln-nandi", lang_name: "Nandi", est_minutes: 3 },
};

const api = vi.hoisted(() => ({ up: true }));
vi.mock("@/lib/api-server", () => ({
  // A visitor: no session cookie, so the sample is the cached, default one (M8-03).
  hasSessionCookie: vi.fn(async () => false),
  apiGet: vi.fn(async (path: string) => {
    if (!api.up) return { ok: false, status: 503 };
    if (path === "/v1/languages") return { ok: true, data: LANGUAGES };
    if (path === "/v1/demo/item?lang=sw") return { ok: true, data: DEMO };
    if (path === "/v1/demo/item?lang=kln-nandi") return { ok: true, data: NANDI_DEMO };
    return { ok: false, status: 404 };
  }),
}));

import LandingPage, { generateMetadata } from "@/app/page";

const fetched: string[] = [];
beforeEach(() => {
  api.up = true;
  fetched.length = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      fetched.push(String(url));
      return new Response("{}", { status: 200 });
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function renderLanding() {
  return render(await LandingPage());
}

describe("availability (from GET /v1/languages, never hard-coded)", () => {
  it("names core and beta courses as available and the rest as on the way", () => {
    const a = availability(LANGUAGES);
    expect(a.available.map((l) => l.code)).toEqual(["sw", "kln-nandi"]);
    expect(a.soon.map((l) => l.code)).toEqual(["ki", "sheng", "en-KE"]);
    expect(a.lead).toBe("Five-minute, voice-first lessons in Kiswahili and Nandi (beta), with Gĩkũyũ, Sheng and Kenyan English on the way.");
    expect(a.heading).toBe("Two to learn now, three on the way");
  });

  it("follows the API when a language's status changes", () => {
    const ki = LANGUAGES.map((l) => (l.code === "ki" ? { ...l, status: "core" as const } : l));
    expect(availability(ki).lead).toBe("Five-minute, voice-first lessons in Kiswahili, Gĩkũyũ and Nandi (beta), with Sheng and Kenyan English on the way.");
    expect(availability(ki).heading).toBe("Three to learn now, two on the way");
    const all = LANGUAGES.map((l) => ({ ...l, status: "core" as const }));
    expect(availability(all).lead).toBe("Five-minute, voice-first lessons in Kiswahili, Nandi, Gĩkũyũ, Sheng and Kenyan English.");
    expect(listOf(["A"])).toBe("A");
  });

  it("puts the same languages in the page description", async () => {
    expect((await generateMetadata()).description).toBe("Voice-first lessons in Kiswahili and Nandi, checked by native speakers before you see them.");
  });
});

describe("landing page", () => {
  it("has the hero heading, derived copy and header links", async () => {
    await renderLanding();
    screen.getByRole("heading", { level: 1, name: "Speak Kenya's languages the way people really talk." }); // getBy* throws if missing or ambiguous
    screen.getByText(/^Five-minute, voice-first lessons in Kiswahili and Nandi \(beta\), with Gĩkũyũ, Sheng and Kenyan English on the way\./);
    const banner = screen.getByRole("banner");
    expect(within(banner).getByRole("link", { name: "Get started" }).getAttribute("href")).toBe("/start");
    expect(within(banner).getByRole("link", { name: "Log in" }).getAttribute("href")).toBe("/save?intent=login");
  });

  it("hero chips: available first, coming soon dashed in their own row", async () => {
    await renderLanding();
    const now = screen.getByRole("list", { name: "Learn now" });
    expect(within(now).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Kiswahili", "NandiBeta"]);
    const soon = screen.getByRole("list", { name: "On the way" });
    const soonChips = within(soon).getAllByRole("listitem");
    expect(soonChips.map((li) => li.textContent)).toEqual(["Gĩkũyũ", "Sheng", "Kenyan English"]);
    for (const chip of soonChips) expect(chip.className).toContain("is-soon");
  });

  it("the hero card is a real verified item: pick, Check, feedback, and nothing is sent", async () => {
    await renderLanding();
    const sample = screen.getByRole("region", { name: "Sample lesson" });
    expect(within(sample).getByText("Habari yako?", { selector: "p" }).getAttribute("lang")).toBe("sw");
    const check = within(sample).getByRole("button", { name: "Check" });
    expect((check as HTMLButtonElement).disabled).toBe(true);
    // No clip in this item: an honest "No audio yet".
    expect(within(sample).getByText("No audio yet")).toBeTruthy();

    const answers = within(sample).getByRole("group", { name: "Answers" });
    fireEvent.click(within(answers).getByRole("button", { name: /Goodbye/ }));
    expect(within(answers).getByRole("button", { name: /Goodbye/ }).getAttribute("aria-pressed")).toBe("true");
    act(() => check.click());
    const sheet = within(sample).getByRole("status");
    expect(within(sheet).getByRole("heading", { name: "Not quite" })).toBeTruthy();
    expect(sheet.textContent).toContain("Habari yako? means “How are you?”.");
    expect(within(answers).getByRole("button", { name: /How are you\?/ }).textContent).toContain("Correct");

    act(() => within(sheet).getByRole("button", { name: "Try again" }).click());
    // Keyboard: 2 picks the second option while focus is in the card.
    fireEvent.keyDown(within(answers).getAllByRole("button")[0]!, { key: "2" });
    act(() => within(sample).getByRole("button", { name: "Check" }).click());
    expect(within(within(sample).getByRole("status")).getByRole("heading", { name: "Correct!" })).toBeTruthy();

    expect(within(sample).getByRole("link", { name: "Try the whole lesson · 5 min" }).getAttribute("href")).toBe("/lesson/sw.u01.l01");
    // Graded here only: no request at all, so nothing reaches /attempts or analytics.
    expect(fetched).toEqual([]);
  });

  it("L-01: one slide per live language, each with its own eyebrow and lesson link", async () => {
    const { container } = await renderLanding();
    const carousel = screen.getByRole("region", { name: "Try a sample question" });
    expect(carousel.getAttribute("aria-roledescription")).toBe("carousel");
    const slides = container.querySelectorAll('[aria-roledescription="slide"]');
    expect([...slides].map((s) => s.getAttribute("aria-label"))).toEqual(["Kiswahili, 1 of 2", "Nandi, 2 of 2"]);
    // Only live languages: no slide for Gĩkũyũ, Sheng or Kenyan English.
    const picker = within(carousel).getByRole("group", { name: "Sample language" });
    expect(within(picker).getAllByRole("button").map((b) => b.textContent)).toEqual(["Kiswahili", "Nandi"]);
    expect(within(carousel).getByText("Kiswahili · Greetings · try it")).toBeTruthy();
    fireEvent.click(within(picker).getByRole("button", { name: "Nandi" }));
    const sample = screen.getByRole("region", { name: "Sample lesson" });
    expect(within(sample).getByText("Nandi · Greetings · try it")).toBeTruthy();
    expect(within(sample).getByText("Chamgei", { selector: "p" }).getAttribute("lang")).toBe("kln");
    expect(within(sample).getByRole("link", { name: "Try the whole lesson · 3 min" }).getAttribute("href")).toBe("/lesson/kln-nandi.u01.l01");
  });

  it("L-01: a language without a sample gets no slide; none at all falls back to the plain card", async () => {
    const { apiGet } = await import("@/lib/api-server");
    const real = vi.mocked(apiGet).getMockImplementation()!;
    vi.mocked(apiGet).mockImplementation(async (path: string, o?: unknown) => (path.includes("kln-nandi") ? { ok: false, status: 404 } : real(path, o as never)) as never);
    const { unmount } = await renderLanding();
    expect(screen.queryByRole("region", { name: "Try a sample question" })).toBeNull();
    screen.getByRole("region", { name: "Sample lesson" });
    unmount();
    vi.mocked(apiGet).mockImplementation(async (path: string, o?: unknown) => (path.startsWith("/v1/demo/") ? { ok: false, status: 404 } : real(path, o as never)) as never);
    await renderLanding();
    screen.getByRole("link", { name: "Pick a language" });
    vi.mocked(apiGet).mockImplementation(real);
  });

  it("grades against the key", () => {
    expect(gradeDemo(DEMO.item, 1)).toBe("correct");
    expect(gradeDemo(DEMO.item, 0)).toBe("incorrect");
    expect(gradeDemo(DEMO.item, 9)).toBe("incorrect");
  });

  it("has every section heading once", async () => {
    await renderLanding();
    for (const heading of ["Hear it. Say it. Keep it.", "Two to learn now, three on the way", "AI you can check.", "Speak Gĩkũyũ, Nandi or Sheng? Help check the course."]) {
      screen.getByRole("heading", { level: 2, name: heading }); // getBy* throws if missing or ambiguous
    }
  });

  it("lists five languages with Nandi's greeting and three coming soon", async () => {
    const { container } = await renderLanding();
    const section = container.querySelector("#languages");
    expect(section).not.toBeNull();
    const languages = within(section as HTMLElement);
    expect(languages.getAllByRole("listitem")).toHaveLength(5);
    expect(section?.querySelector('a[href="/start?lang=sw"]')).not.toBeNull();
    expect(section?.querySelector('a[href="/start?lang=kln-nandi"]')?.textContent).toContain("Chamgei! Iamunee?");
    expect(languages.getAllByText("Coming soon", { exact: true })).toHaveLength(3);
    // Gĩkũyũ waits for native reviewers (owner decision 2026-11-23): no course link, a sign-up link.
    expect(section?.querySelector('a[href="/start?lang=ki"]')).toBeNull();
    expect(languages.getByRole("link", { name: "Speak Gĩkũyũ? Help us build it" }).getAttribute("href")).toBe("/reviewers/join?lang=ki");
  });

  it("still renders when the API is down: fallback languages and a plain sample card", async () => {
    api.up = false;
    await renderLanding();
    const sample = screen.getByRole("region", { name: "Sample lesson" });
    expect(within(sample).getByRole("link", { name: "Pick a language" }).getAttribute("href")).toBe("/start");
    screen.getByRole("list", { name: "On the way" });
  });

  it("scopes the in-page link and the footer line", async () => {
    await renderLanding();
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "How the AI is checked" }).getAttribute("href")).toBe("#trust");
    within(screen.getByRole("contentinfo")).getByText(/See you tomorrow\./);
  });

  it("C-01: the footer links the privacy notice and the terms", async () => {
    await renderLanding();
    const legal = within(screen.getByRole("contentinfo")).getByRole("navigation", { name: "Privacy and terms" });
    expect(within(legal).getByRole("link", { name: "Privacy" }).getAttribute("href")).toBe("/privacy");
    expect(within(legal).getByRole("link", { name: "Terms" }).getAttribute("href")).toBe("/terms");
  });
});
