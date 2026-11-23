/**
 * Unit-level mirror of the "landing without JavaScript" e2e (e2e/journey.spec.ts). Testing
 * Library's getBy* throw when more than one element matches, like Playwright's strict mode, so an
 * ambiguous locator fails here before CI.
 */
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api-server", () => ({
  // The API being down must not break the landing page: it falls back to the known languages.
  apiGet: vi.fn(async () => ({ ok: false, status: 503 })),
}));

import LandingPage from "@/app/page";

afterEach(cleanup);

async function renderLanding() {
  render(await LandingPage());
}

describe("landing page (no-JS content)", () => {
  it("has the hero heading and header links", async () => {
    await renderLanding();
    screen.getByRole("heading", { level: 1, name: "Speak Kenya's languages the way people really talk." }); // getBy* throws if missing or ambiguous
    const banner = screen.getByRole("banner");
    expect(within(banner).getByRole("link", { name: "Get started" }).getAttribute("href")).toBe("/start");
    expect(within(banner).getByRole("link", { name: "Log in" }).getAttribute("href")).toBe("/save?intent=login");
  });

  it("puts the hero lesson card in its own 'Sample lesson' region", async () => {
    await renderLanding();
    // "Iamunee?" appears twice on the page (hero card and the Nandi language card): page-wide
    // lookups are ambiguous, which is why the e2e scopes to the region.
    expect(screen.getAllByText(/Iamunee\?/).length).toBeGreaterThanOrEqual(2);

    const sample = screen.getByRole("region", { name: "Sample lesson" });
    const target = within(sample).getByText("Iamunee?");
    expect(target.getAttribute("lang")).toBe("kln");
    const answers = within(sample).getByRole("list", { name: "Answers" });
    const correct = within(answers)
      .getAllByRole("listitem")
      .filter((li) => li.textContent?.includes("How are you doing?"));
    expect(correct).toHaveLength(1);
    expect(correct[0]?.textContent).toContain("Correct");
  });

  it("has every section heading once", async () => {
    await renderLanding();
    for (const heading of [
      "Hear it. Say it. Keep it.",
      "Five languages to start",
      "AI you can check.",
      "Speak Gĩkũyũ, Nandi or Sheng? Help check the course.",
    ]) {
      screen.getByRole("heading", { level: 2, name: heading }); // getBy* throws if missing or ambiguous
    }
  });

  it("lists five languages with Nandi's greeting and three coming soon", async () => {
    const { container } = render(await LandingPage());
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

  it("scopes the in-page link and the footer line", async () => {
    await renderLanding();
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "How the AI is checked" }).getAttribute("href")).toBe("#trust");
    within(screen.getByRole("contentinfo")).getByText(/See you tomorrow\./);
  });
});
