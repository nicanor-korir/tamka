import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { JoinForm } from "@/app/reviewers/join/JoinForm";
import { FALLBACK_LANGUAGES } from "@/lib/languages";
import { REVIEW_SIGNUP_LANGS, dialectHint, helpReviewCopy, helpWantedCopy, interestPayload, learningDecline, reviewerJoinHref } from "@/lib/reviewers";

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
    expect(reviewerJoinHref("kln-nandi")).toBe("/reviewers/join?lang=kln-nandi");
    expect(reviewerJoinHref()).toBe("/reviewers/join");
    expect(helpWantedCopy("Gĩkũyũ")).toBe("Speak Gĩkũyũ? Help us build it");
    expect(helpReviewCopy("Sheng")).toBe("Speak Sheng? Help review it");
  });

  it("asks Kiswahili, Nandi and Sheng speakers (Sheng is paused for learners, open for reviewers)", () => {
    expect(REVIEW_SIGNUP_LANGS).toEqual(["sw", "kln-nandi", "sheng"]);
    expect(FALLBACK_LANGUAGES.map((l) => l.code)).toEqual(expect.arrayContaining([...REVIEW_SIGNUP_LANGS]));
  });

  it("gives a dialect hint per language, in English", () => {
    expect(dialectHint("kln-nandi")).toBe("For Nandi, the area you're from.");
    expect(dialectHint("sheng")).toBe("For Sheng, the city or estate where you speak it.");
    expect(dialectHint("sw")).toContain("Where you grew up");
  });

  it("normalises the payload to NFC and drops empty text", () => {
    const nfd = "Gĩkũyũ";
    const body = interestPayload({
      email: " Me@Example.com ",
      lang: "ki",
      proficiency: "native",
      dialect: `  ${nfd}   Nyeri `,
      note: ` ${nfd} `,
      canRecord: true,
      consent: true,
    });
    expect(body).toEqual({ email: "me@example.com", lang: "ki", proficiency: "native", dialect: "Gĩkũyũ Nyeri", note: "Gĩkũyũ", can_record: true, consent: true });
    const empty = interestPayload({ email: "a@b.co", lang: "ki", proficiency: "fluent", dialect: " ", note: "  ", canRecord: false, consent: false, website: "" });
    expect(empty.note).toBeNull();
    expect(empty.dialect).toBeNull();
    expect("website" in empty).toBe(false);
  });
});

describe("<JoinForm>", () => {
  const form = (lang = "ki") => render(<JoinForm languages={FALLBACK_LANGUAGES} initialLang={lang} />);

  it("prefills the language, needs a level and consent, then sends the form", async () => {
    const { container } = form();
    expect(screen.getByRole("heading", { level: 1, name: "Help us build Gĩkũyũ" })).toBeTruthy();
    expect((screen.getByLabelText("Language") as HTMLSelectElement).value).toBe("ki");
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);

    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "me@example.com" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
    });
    expect(screen.getByText("Choose how well you speak Gĩkũyũ.")).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByLabelText("Native speaker"));

    fireEvent.click(screen.getByLabelText("Native speaker"));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
    });
    expect(screen.getByText("Tick the box so we may email you about reviewing.")).toBeTruthy();
    expect(requests).toEqual([]);

    fireEvent.change(screen.getByLabelText(/Dialect or area/), { target: { value: "Nyeri" } });
    fireEvent.click(screen.getByLabelText(/I can record audio/));
    fireEvent.change(screen.getByLabelText(/Anything else/), { target: { value: "Weekends only" } });
    fireEvent.click(screen.getByLabelText("Tamka may email me about reviewing Gĩkũyũ."));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
    });
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "Thank you!" })).toBeTruthy());
    expect(screen.getByRole("status").textContent).toBe("We'll email you about reviewing Gĩkũyũ.");
    const sent = requests.find((r) => r.url === "/api/v1/reviewer-interest")!;
    expect(sent.headers["X-CSRF-Token"]).toBe("tok123");
    expect(sent.body).toEqual({
      email: "me@example.com",
      lang: "ki",
      proficiency: "native",
      dialect: "Nyeri",
      note: "Weekends only",
      can_record: true,
      consent: true,
    });
  });

  it("Sheng can be chosen, and its dialect hint asks for the city or estate", () => {
    form("sheng");
    expect((screen.getByLabelText("Language") as HTMLSelectElement).value).toBe("sheng");
    expect(screen.getByRole("heading", { level: 1, name: "Help us build Sheng" })).toBeTruthy();
    expect(screen.getByText("For Sheng, the city or estate where you speak it.")).toBeTruthy();
    expect(screen.getByRole("group", { name: "How well do you speak Sheng?" })).toBeTruthy();
  });

  it("thanks learners politely and sends nothing", async () => {
    form("kln-nandi");
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "me@example.com" } });
    fireEvent.click(screen.getByLabelText("Still learning"));
    expect(screen.getAllByText(learningDecline("Nandi")).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByLabelText("Tamka may email me about reviewing Nandi."));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
    });
    expect(screen.getByRole("alert").textContent).toBe(learningDecline("Nandi"));
    expect(requests).toEqual([]);
  });

  it("hides the honeypot from people and screen readers", () => {
    const { container } = form();
    const trap = container.querySelector<HTMLInputElement>('input[name="website"]')!;
    expect(trap.tabIndex).toBe(-1);
    expect(trap.closest('[aria-hidden="true"]')).not.toBeNull();
  });

  it("rejects an obvious typo before sending and explains a rate limit", async () => {
    form();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "not-an-email" } });
    fireEvent.click(screen.getByLabelText("Fluent, but not my first language"));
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
