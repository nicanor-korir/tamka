import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { JoinForm } from "@/app/reviewers/join/JoinForm";
import { FALLBACK_LANGUAGES } from "@/lib/languages";
import { helpWantedCopy, interestPayload, reviewerJoinHref } from "@/lib/reviewers";

const requests: Array<{ url: string; body: unknown; headers: Record<string, string> }> = [];
let status = 204;

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  requests.length = 0;
  status = 204;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      requests.push({ url, body: init.body ? JSON.parse(String(init.body)) : null, headers: (init.headers ?? {}) as Record<string, string> });
      if (status === 204) return new Response(null, { status: 204 });
      return new Response(JSON.stringify({ error: { code: "rate_limited", message: "slow down" } }), { status });
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.cookie = "tamka_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("reviewer sign-up helpers", () => {
  it("builds the link and the card copy", () => {
    expect(reviewerJoinHref("ki")).toBe("/reviewers/join?lang=ki");
    expect(reviewerJoinHref()).toBe("/reviewers/join");
    expect(helpWantedCopy("Gĩkũyũ")).toBe("Speak Gĩkũyũ? Help us build it");
  });

  it("normalises the payload to NFC and drops an empty note", () => {
    const nfd = "Gĩkũyũ";
    const body = interestPayload({ email: " Me@Example.com ", lang: "ki", note: ` ${nfd} `, consent: true });
    expect(body).toEqual({ email: "me@example.com", lang: "ki", note: "Gĩkũyũ", consent: true });
    expect(interestPayload({ email: "a@b.co", lang: "ki", note: "  ", consent: false }).note).toBeNull();
  });
});

describe("<JoinForm>", () => {
  const form = () => render(<JoinForm languages={FALLBACK_LANGUAGES} initialLang="ki" />);

  it("prefills the language, needs consent, then sends the form", async () => {
    const { container } = form();
    expect(screen.getByRole("heading", { level: 1, name: "Help us build Gĩkũyũ" })).toBeTruthy();
    expect((screen.getByLabelText("Language") as HTMLSelectElement).value).toBe("ki");
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);

    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "me@example.com" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
    });
    expect(screen.getByText("Tick the box so we may email you about reviewing.")).toBeTruthy();
    expect(requests).toEqual([]);

    fireEvent.change(screen.getByLabelText(/Which dialect/), { target: { value: "Nyeri" } });
    fireEvent.click(screen.getByLabelText("Tamka may email me about reviewing Gĩkũyũ."));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
    });
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "Thank you!" })).toBeTruthy());
    expect(screen.getByRole("status").textContent).toBe("We'll email you about reviewing Gĩkũyũ.");
    const sent = requests.find((r) => r.url === "/api/v1/reviewer-interest")!;
    expect(sent.headers["X-CSRF-Token"]).toBe("tok123");
    expect(sent.body).toEqual({ email: "me@example.com", lang: "ki", note: "Nyeri", consent: true });
  });

  it("rejects an obvious typo before sending and explains a rate limit", async () => {
    form();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "not-an-email" } });
    fireEvent.click(screen.getByLabelText("Tamka may email me about reviewing Gĩkũyũ."));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
    });
    expect(screen.getByText("Enter an email address, like name@example.com.")).toBeTruthy();
    expect(requests).toEqual([]);

    status = 429;
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "me@example.com" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
    });
    await waitFor(() => expect(screen.getByText("Thanks, we already have your details. You can send the form again tomorrow.")).toBeTruthy());
  });
});
