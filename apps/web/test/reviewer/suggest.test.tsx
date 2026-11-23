import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SuggestWordForm, validateSuggestion } from "@/app/reviewer/suggest/SuggestWordForm";

const LANGS = { sw: ["standard"], "kln-nandi": ["nandi"] };
const posts: Array<{ url: string; body: unknown }> = [];
let reply: () => Response;

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  posts.length = 0;
  reply = () => new Response(JSON.stringify({ lexeme_id: "sw.new_word", task_id: "t-1", trust: "pending_review" }), { status: 201 });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      posts.push({ url, body: init.body ? JSON.parse(String(init.body)) : undefined });
      return reply();
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const type = (label: string, value: string) => act(() => void fireEvent.change(screen.getByLabelText(label), { target: { value } }));
const send = async () => act(async () => void fireEvent.click(screen.getByRole("button", { name: "Send suggestion" })));

describe("SuggestWordForm (design: Suggest a word)", () => {
  it("languages as pressed chips, labelled fields, live preview and what happens next", () => {
    render(<SuggestWordForm languages={LANGS} />);
    const group = screen.getByRole("group", { name: "Language" });
    expect(screen.getByRole("button", { name: "Kiswahili" }).getAttribute("aria-pressed")).toBe("true");
    expect(group.querySelectorAll("button")).toHaveLength(2);
    expect(screen.getByLabelText("Word or phrase").getAttribute("lang")).toBe("sw");
    expect(screen.getByText("[new word]")).toBeTruthy();
    type("Word or phrase", "[new word] typed");
    type("What it means", "a placeholder meaning");
    expect(screen.getByText("[new word] typed", { selector: "p" }).getAttribute("lang")).toBe("sw");
    expect(screen.getByText("a placeholder meaning", { selector: "p" })).toBeTruthy();
    expect(screen.getByText("Pending review")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "What happens next" })).toBeTruthy();
    expect(screen.getByText(/Two Kiswahili reviewers check it/)).toBeTruthy();
    // Switching language changes the dialect choices and the preview tag.
    act(() => screen.getByRole("button", { name: "Nandi" }).click());
    const dialect = screen.getByLabelText("Where do people say it?") as HTMLSelectElement;
    expect([...dialect.options].map((o) => o.value)).toEqual(["nandi"]);
    expect(screen.getByLabelText("Word or phrase").getAttribute("lang")).toBe("kln");
  });

  it("a lead for the language may approve their own word (owner decision 2026-11-23)", async () => {
    render(<SuggestWordForm languages={LANGS} leads={["sw"]} />);
    expect(screen.getByText(/You're a Kiswahili lead, so you can approve your own word/)).toBeTruthy();
    act(() => screen.getByRole("button", { name: "Nandi" }).click());
    expect(screen.getByText(/You can't approve your own word/)).toBeTruthy();
    act(() => screen.getByRole("button", { name: "Kiswahili" }).click());
    type("Word or phrase", "[new word]");
    type("What it means", "a placeholder meaning");
    await send();
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("as a lead you can approve it yourself"));
  });

  it("required fields: errors next to the field, announced, focus moves to the first one; nothing is sent", async () => {
    render(<SuggestWordForm languages={LANGS} />);
    await send();
    const word = screen.getByLabelText("Word or phrase");
    expect(word.getAttribute("aria-invalid")).toBe("true");
    expect(document.getElementById(word.getAttribute("aria-describedby")!)?.textContent).toBe("Type the word or phrase.");
    expect(screen.getByLabelText("What it means").getAttribute("aria-invalid")).toBe("true");
    expect(document.activeElement).toBe(word);
    expect(screen.getByText(/Check the highlighted fields/).closest("[aria-live]")).toBeTruthy();
    expect(posts).toEqual([]);
    expect(validateSuggestion("x".repeat(81), "y").text).toMatch(/under 80/);
  });

  it("sends NFC, trimmed fields with the dialect and politeness, then thanks and offers another", async () => {
    render(<SuggestWordForm languages={LANGS} initialLang="sw" />);
    type("Word or phrase", "  [ĩ word]  ".normalize("NFD"));
    type("What it means", " a  placeholder ");
    type("Use it in a sentence (optional)", "[placeholder sentence]");
    act(() => screen.getByRole("radio", { name: "Casual, among friends" }).click());
    type("Kind of word (optional)", "noun");
    await send();
    expect(posts).toEqual([
      {
        url: "/api/v1/reviewer/lexemes",
        body: { lang: "sw", text: "[ĩ word]", gloss_en: "a placeholder", register: "informal", dialect: "standard", pos: "noun", example: "[placeholder sentence]" },
      },
    ]);
    await waitFor(() => expect(screen.getByRole("heading", { name: "Thank you! Your word is waiting for review" })).toBeTruthy());
    expect(screen.getByRole("status").textContent).toMatch(/sw\.new_word/);
    expect(screen.getByRole("link", { name: "Back to the review queue" }).getAttribute("href")).toBe("/reviewer");
    act(() => screen.getByRole("button", { name: "Suggest another word" }).click());
    expect((screen.getByLabelText("Word or phrase") as HTMLInputElement).value).toBe("");
  });

  it("a duplicate shows the API's message on the word field", async () => {
    reply = () => new Response(JSON.stringify({ error: { code: "duplicate_lexeme", message: "That word is already in the lexicon as sw.asante.", lexeme_id: "sw.asante" } }), { status: 409 });
    render(<SuggestWordForm languages={LANGS} />);
    type("Word or phrase", "Asante");
    type("What it means", "thank you");
    await send();
    await waitFor(() => expect(screen.getByText("That word is already in the lexicon as sw.asante.")).toBeTruthy());
    expect(screen.getByLabelText("Word or phrase").getAttribute("aria-invalid")).toBe("true");
  });

  it("other errors appear in the live region", async () => {
    reply = () => new Response(JSON.stringify({ error: { code: "rate_limited", message: "That's a lot of words today." } }), { status: 429 });
    render(<SuggestWordForm languages={LANGS} />);
    type("Word or phrase", "[word]");
    type("What it means", "[meaning]");
    await send();
    await waitFor(() => expect(screen.getByText("That's a lot of words today.").closest("[aria-live]")).toBeTruthy());
  });

  it("has no axe violations, empty and with errors", async () => {
    const { container } = render(<SuggestWordForm languages={LANGS} />);
    let results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
    await send();
    results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});
