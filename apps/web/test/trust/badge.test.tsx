import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, describe, expect, it } from "vitest";
import { TrustInfo } from "@/components/trust/TrustInfo";
import type { ReportTarget } from "@/lib/trust/types";

afterEach(cleanup);

const target: ReportTarget = { itemId: "ki.u01.l01.i02", text: "Nĩ wega", textLang: "ki", gloss: "thank you", trust: "verified", lang: "ki" };

const STATES = [
  ["verified", "Native-verified"],
  ["pending_review", "Pending review"],
  ["ai_generated", "AI-generated"],
] as const;

describe("TrustInfo: badge + explainer (M5-01)", () => {
  it.each(STATES)("%s: badge and explainer match the snapshot", async (status, label) => {
    const { container } = render(<TrustInfo status={status} origin="ai_assisted" report={{ ...target, trust: status }} />);
    const badge = screen.getByRole("button", { name: `${label}: what does this mean?` });
    expect(badge.getAttribute("aria-haspopup")).toBe("dialog");
    expect(badge.getAttribute("aria-expanded")).toBe("false");
    expect(container.innerHTML).toMatchSnapshot("badge");

    act(() => badge.click());
    const dialog = await screen.findByRole("dialog", { name: label });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(badge.getAttribute("aria-expanded")).toBe("true");
    expect(dialog.outerHTML.replace(/«r[0-9a-z]+»|_r_[0-9a-z]+_/g, "ID")).toMatchSnapshot("explainer");
  });

  it("Escape closes the explainer and focus goes back to the badge", async () => {
    render(<TrustInfo status="pending_review" report={target} />);
    const badge = screen.getByRole("button", { name: "Pending review: what does this mean?" });
    badge.focus();
    act(() => badge.click());
    const dialog = await screen.findByRole("dialog", { name: "Pending review" });
    // The primary action is focused first.
    expect(document.activeElement).toBe(within(dialog).getByRole("button", { name: "Report a problem" }));
    act(() => void fireEvent.keyDown(dialog, { key: "Escape" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(badge);
  });

  it("Report a problem opens the report sheet for the item; closing it returns to the badge", async () => {
    render(<TrustInfo status="verified" report={target} />);
    const badge = screen.getByRole("button", { name: "Native-verified: what does this mean?" });
    act(() => badge.click());
    act(() => screen.getByRole("button", { name: "Report a problem" }).click());
    const sheet = await screen.findByRole("dialog", { name: "Report a problem" });
    expect(within(sheet).getByText("Nĩ wega").getAttribute("lang")).toBe("ki");
    act(() => within(sheet).getByRole("button", { name: "Close" }).click());
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(badge);
  });

  it("without an item id there's no report button, just where to report", async () => {
    render(<TrustInfo status="verified" label="Verified" noReportNote="Use Report a problem on a lesson." />);
    act(() => screen.getByRole("button", { name: "Verified: what does this mean?" }).click());
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByRole("button", { name: "Report a problem" })).toBeNull();
    expect(within(dialog).getByText("Use Report a problem on a lesson.")).toBeTruthy();
  });

  it("Tab stays inside the explainer", async () => {
    render(<TrustInfo status="ai_generated" report={target} />);
    act(() => screen.getByRole("button", { name: /AI-generated/ }).click());
    const dialog = await screen.findByRole("dialog");
    const close = within(dialog).getByRole("button", { name: "Close" });
    const report = within(dialog).getByRole("button", { name: "Report a problem" });
    report.focus();
    act(() => void fireEvent.keyDown(report, { key: "Tab" }));
    expect(document.activeElement).toBe(close);
    act(() => void fireEvent.keyDown(close, { key: "Tab", shiftKey: true }));
    expect(document.activeElement).toBe(report);
  });

  it("has no axe violations with the explainer open", async () => {
    render(<TrustInfo status="verified" report={target} />);
    act(() => screen.getByRole("button", { name: /Native-verified/ }).click());
    const results = await axe.run(document.body, { rules: { "color-contrast": { enabled: false }, region: { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});
