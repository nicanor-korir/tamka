import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ReportSheet } from "@/components/trust/ReportSheet";
import { REPORT_DETAILS_MAX, type ReportTarget } from "@/lib/trust/types";

const target: ReportTarget = { itemId: "ki.u01.l01.i02", text: "Nĩ wega", textLang: "ki", gloss: "thank you", trust: "verified", lang: "ki" };

let reply: () => Response;
const posts: Array<{ url: string; body: Record<string, unknown>; headers: Record<string, string> }> = [];

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  posts.length = 0;
  reply = () => new Response(JSON.stringify({ report_id: "r1", task_id: "t1" }), { status: 201 });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      posts.push({ url, body: JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>, headers: init.headers as Record<string, string> });
      return reply();
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.cookie = "tamka_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

function open(onClose = vi.fn()) {
  render(<ReportSheet target={target} onClose={onClose} />);
  return { onClose, sheet: screen.getByRole("dialog", { name: "Report a problem" }) };
}

describe("ReportSheet (M5-04)", () => {
  it("shows the item with its badge, the seven reasons as radios and the reviewer note", () => {
    const { sheet } = open();
    expect(within(sheet).getByText("Nĩ wega").getAttribute("lang")).toBe("ki");
    expect(within(sheet).getByText("= thank you")).toBeTruthy();
    expect(within(sheet).getByText("Native-verified")).toBeTruthy();
    const group = within(sheet).getByRole("group", { name: "What's wrong?" });
    expect(within(group).getAllByRole("radio").map((r) => (r as HTMLInputElement).value)).toEqual([
      "wrong_word",
      "unnatural",
      "wrong_dialect",
      "spelling",
      "audio",
      "offensive",
      "other",
    ]);
    expect(within(sheet).getByText("Goes to Gĩkũyũ reviewers. We'll tell you when it's fixed.")).toBeTruthy();
    // Focus starts on the first reason.
    expect(document.activeElement).toBe(within(group).getAllByRole("radio")[0]);
  });

  it("needs a reason before sending", async () => {
    const { sheet } = open();
    act(() => within(sheet).getByRole("button", { name: "Send report" }).click());
    expect(within(sheet).getByRole("alert").textContent).toBe("Choose what's wrong first.");
    expect(posts).toHaveLength(0);
  });

  it("counts details up to 500 characters", () => {
    const { sheet } = open();
    const details = within(sheet).getByLabelText("Tell us more (optional)") as HTMLTextAreaElement;
    expect(details.maxLength).toBe(REPORT_DETAILS_MAX);
    expect(details.getAttribute("aria-describedby")).toBeTruthy();
    fireEvent.change(details, { target: { value: "Tunasema" } });
    expect(within(sheet).getByText("8 of 500 characters")).toBeTruthy();
    fireEvent.change(details, { target: { value: "x".repeat(600) } });
    expect(details.value).toHaveLength(500);
    expect(within(sheet).getByText("500 of 500 characters")).toBeTruthy();
  });

  it("posts the item, reason and NFC details with the CSRF header, then thanks the learner", async () => {
    const { sheet } = open();
    fireEvent.click(within(sheet).getByRole("radio", { name: "Sounds unnatural" }));
    fireEvent.change(within(sheet).getByLabelText("Tell us more (optional)"), { target: { value: "  Nĩ wega mũno  " } });
    await act(async () => within(sheet).getByRole("button", { name: "Send report" }).click());
    await waitFor(() => expect(within(sheet).getByText("Thanks — a reviewer will look at it.")).toBeTruthy());
    expect(posts).toHaveLength(1);
    expect(posts[0]!.url).toBe("/api/v1/reports");
    expect(posts[0]!.body).toEqual({ item_id: "ki.u01.l01.i02", reason: "unnatural", details: "Nĩ wega mũno" });
    expect(posts[0]!.headers["X-CSRF-Token"]).toBe("tok123");
  });

  it("leaves details out when empty", async () => {
    const { sheet } = open();
    fireEvent.click(within(sheet).getByRole("radio", { name: "Audio problem" }));
    await act(async () => within(sheet).getByRole("button", { name: "Send report" }).click());
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]!.body).toEqual({ item_id: "ki.u01.l01.i02", reason: "audio" });
  });

  it("429: a friendly limit message, no error", async () => {
    reply = () => new Response(JSON.stringify({ error: { code: "rate_limited", message: "x" } }), { status: 429 });
    const { sheet } = open();
    fireEvent.click(within(sheet).getByRole("radio", { name: "Spelling" }));
    await act(async () => within(sheet).getByRole("button", { name: "Send report" }).click());
    await waitFor(() => expect(within(sheet).getByText(/You've sent a lot of reports today/)).toBeTruthy());
    expect(within(sheet).queryByRole("alert")).toBeNull();
    expect(within(sheet).getByRole("button", { name: "Done" })).toBeTruthy();
  });

  it("other errors keep the form with the API's message", async () => {
    reply = () => new Response(JSON.stringify({ error: { code: "item_not_found", message: "Item gone" } }), { status: 404 });
    const { sheet } = open();
    fireEvent.click(within(sheet).getByRole("radio", { name: "Spelling" }));
    await act(async () => within(sheet).getByRole("button", { name: "Send report" }).click());
    await waitFor(() => expect(within(sheet).getByRole("alert").textContent).toBe("Item gone"));
    expect(within(sheet).getByRole("button", { name: "Send report" })).toBeTruthy();
  });

  it("Escape and the X close it; keys don't leak to the page", () => {
    const onKey = vi.fn();
    window.addEventListener("keydown", onKey);
    const { sheet, onClose } = open();
    fireEvent.keyDown(within(sheet).getAllByRole("radio")[0]!, { key: "2" });
    expect(onKey).not.toHaveBeenCalled();
    fireEvent.keyDown(sheet, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    fireEvent.click(within(sheet).getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(2);
    window.removeEventListener("keydown", onKey);
  });

  it("traps focus", () => {
    const { sheet } = open();
    const close = within(sheet).getByRole("button", { name: "Close" });
    const send = within(sheet).getByRole("button", { name: "Send report" });
    send.focus();
    fireEvent.keyDown(send, { key: "Tab" });
    expect(document.activeElement).toBe(close);
    fireEvent.keyDown(close, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(send);
  });

  it("has no axe violations", async () => {
    open();
    const results = await axe.run(document.body, { rules: { "color-contrast": { enabled: false }, region: { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});
