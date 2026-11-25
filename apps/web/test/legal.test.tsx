/**
 * C-01: /privacy and /terms (drafts written from docs/09 and the built behaviour), the visible
 * draft line, the contact from GET /v1/legal (with a fallback), and the footer links on the
 * landing page and /settings.
 */
import { cleanup, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LegalLinks } from "@/components/legal/LegalLinks";
import { LEGAL_UPDATED, draftLine, legalDate } from "@/lib/legal";

const api = vi.hoisted(() => ({ legal: null as unknown }));
vi.mock("@/lib/api-server", () => ({
  hasSessionCookie: vi.fn(async () => false),
  apiGet: vi.fn(async (path: string) => {
    if (path === "/v1/legal" && api.legal) return { ok: true, data: api.legal };
    return { ok: false, status: 503 };
  }),
}));

import PrivacyPage from "@/app/privacy/page";
import TermsPage from "@/app/terms/page";

beforeEach(() => {
  api.legal = { contact_email: "privacy@tamka.example", deletion_grace_days: 30, deletion_final_action: "retain" };
});
afterEach(() => cleanup());

const noAxe = async (container: HTMLElement) => {
  const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
  expect(results.violations.map((v) => v.id)).toEqual([]);
};

describe("legal helpers", () => {
  it("dates the draft", () => {
    expect(legalDate("2026-11-25")).toBe("25 November 2026");
    expect(draftLine("2026-01-03")).toBe("Draft: last updated 3 January 2026");
    expect(LEGAL_UPDATED).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });
});

describe("/privacy", () => {
  it("is a dated draft with the contact, the Kenya Data Protection Act and the deletion policy", async () => {
    const { container } = render(await PrivacyPage());
    expect(screen.getByRole("heading", { level: 1, name: "Privacy notice" })).toBeTruthy();
    expect(screen.getByText(draftLine())).toBeTruthy();
    expect(container.textContent).toContain("Data Protection Act, 2019");
    expect(container.textContent).toContain("For 30 days you can change your mind by signing in again");
    expect(container.textContent).toContain("Tamka never uploads or keeps it"); // Speak
    expect(container.textContent).toContain("a key that changes every 30 days"); // analytics
    expect(screen.getByRole("link", { name: "privacy@tamka.example" }).getAttribute("href")).toBe("mailto:privacy@tamka.example");
    expect(screen.getByRole("table", { name: "What Tamka keeps, and for how long" })).toBeTruthy();
    expect(screen.getAllByRole("link", { name: "Terms" })[0]!.getAttribute("href")).toBe("/terms");
    await noAxe(container);
  });

  it("follows the server's final action, and falls back when the API is down", async () => {
    api.legal = { contact_email: null, deletion_grace_days: 30, deletion_final_action: "anonymise" };
    const { container } = render(await PrivacyPage());
    expect(container.textContent).toContain("Your email, name and settings are then removed");
    expect(container.textContent).toContain("hasn't set a contact address yet");
    cleanup();
    api.legal = null;
    const down = render(await PrivacyPage());
    expect(down.container.textContent).toContain("By default Tamka keeps the data it holds");
    expect(screen.getByText(draftLine())).toBeTruthy();
  });
});

describe("/terms", () => {
  it("is a dated draft that links the privacy notice", async () => {
    const { container } = render(await TermsPage());
    expect(screen.getByRole("heading", { level: 1, name: "Terms of use" })).toBeTruthy();
    expect(screen.getByText(draftLine())).toBeTruthy();
    expect(screen.getByRole("link", { name: "privacy notice" }).getAttribute("href")).toBe("/privacy");
    expect(container.textContent).toContain("Never approve something you're unsure of");
    await noAxe(container);
  });
});

describe("<LegalLinks>", () => {
  it("links Privacy and Terms in a named navigation", () => {
    render(<LegalLinks />);
    const nav = screen.getByRole("navigation", { name: "Privacy and terms" });
    expect([...nav.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toEqual(["/privacy", "/terms"]);
  });
});
