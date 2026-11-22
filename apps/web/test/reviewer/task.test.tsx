import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TaskCard } from "@/app/reviewer/TaskCard";
import { correctionFrom, draftFrom } from "@/lib/trust/correction";
import type { DecisionIn } from "@/lib/trust/types";
import { ITEMS, detail } from "./fixtures";

let onDecide: ReturnType<typeof vi.fn<(body: DecisionIn) => void>>;
beforeEach(() => {
  onDecide = vi.fn<(body: DecisionIn) => void>();
  vi.stubGlobal(
    "Audio",
    class {
      src = "";
      play() {
        return Promise.resolve();
      }
      pause() {}
    },
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** jsdom doesn't toggle <details> on a summary click. */
function openEditor() {
  const details = screen.getByText("Your correction (optional)").closest("details") as HTMLDetailsElement;
  act(() => {
    details.open = true;
    details.dispatchEvent(new Event("toggle"));
  });
}

const key = (k: string, target: Element | Window = window) => act(() => void fireEvent.keyDown(target, { key: k }));

describe("TaskCard: the item per type", () => {
  it("choose_meaning: target prompt with lang, English options with the correct one marked by a word", () => {
    render(<TaskCard detail={detail("choose_meaning")} busy={false} onDecide={onDecide} />);
    expect(screen.getByRole("heading", { level: 2, name: "Is this natural Kiswahili?" })).toBeTruthy();
    expect(screen.getByText("tatu", { selector: "p" }).getAttribute("lang")).toBe("sw");
    const options = within(screen.getByRole("list", { name: "Options" })).getAllByRole("listitem");
    expect(options.map((o) => o.textContent)).toEqual(["threeCorrect", "two", "five", "four"]);
    expect(options[0]!.querySelector("span")?.getAttribute("lang")).toBeNull();
    expect(screen.getByText("No automatic checks for hand-written content.")).toBeTruthy();
    expect(screen.getByText("Hand-written course content.")).toBeTruthy();
    expect(screen.getByText("No audio yet.")).toBeTruthy();
    expect(screen.getByText("New content")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Pending review: what does this mean?" })).toBeTruthy();
    expect(screen.getByText("Source: seed-kit")).toBeTruthy();
    expect(screen.getByRole("progressbar", { name: "Approvals" }).getAttribute("aria-valuenow")).toBe("0");
    expect(screen.getByText("0 of 2")).toBeTruthy();
  });

  it("choose_target: English source, target-language options with lang", () => {
    render(<TaskCard detail={detail("choose_target")} busy={false} onDecide={onDecide} />);
    expect(screen.getByText("tomatoes")).toBeTruthy();
    const options = within(screen.getByRole("list", { name: "Options" })).getAllByRole("listitem");
    expect(options[1]!.textContent).toBe("nyanyaCorrect");
    expect(options[1]!.querySelector("span")?.getAttribute("lang")).toBe("sw");
  });

  it("listen_type: hint, accepted answers and audio with its synthetic label", () => {
    render(<TaskCard detail={detail("listen_type")} busy={false} onDecide={onDecide} />);
    expect(within(screen.getByRole("list", { name: "Accepted answers" })).getByText("Nataka").getAttribute("lang")).toBe("sw");
    expect(screen.getByRole("button", { name: "Play Nataka (synthetic voice)" })).toBeTruthy();
    expect(screen.getByText("Synthetic voice")).toBeTruthy();
  });

  it("match_pairs: a table of pairs", () => {
    render(<TaskCard detail={detail("match_pairs")} busy={false} onDecide={onDecide} />);
    const rows = within(screen.getByRole("table")).getAllByRole("row");
    expect(rows.map((r) => r.textContent)).toEqual(["KiswahiliEnglish", "nyanyatomatoes", "vitunguuonions"]);
    expect(screen.getByText("Pairs can't be edited here yet. Reject with a reason, or fix the explanation.")).toBeTruthy();
  });

  it("shows checks, reports, history and dialects when present", () => {
    render(
      <TaskCard
        detail={detail("choose_meaning", {
          checks: { lexicon: true, back_translation: false, note: "tone not checked" },
          reports: [{ reason: "unnatural", details: "Tunasema tofauti", created_at: "2026-11-21T09:00:00Z" }],
          history: [
            { reviewer: "another reviewer", decision: "approve", dialect: "standard", reasons: [], item_revision: 1, created_at: "2026-11-21T10:00:00Z" },
            { reviewer: "you", decision: "skip", dialect: null, reasons: [], item_revision: 1, created_at: "2026-11-21T11:00:00Z" },
          ],
          dialects: ["coast", "standard"],
        })}
        busy={false}
        onDecide={onDecide}
      />,
    );
    expect(screen.getByText(/Lexicon: passed/)).toBeTruthy();
    expect(screen.getByText(/Back translation: failed/)).toBeTruthy();
    expect(screen.getByText(/Note: tone not checked/)).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Learner reports (1)" })).toBeTruthy();
    expect(screen.getByText("“Tunasema tofauti”")).toBeTruthy();
    expect(screen.getByText(/Another reviewer approved revision 1 \(standard\)/)).toBeTruthy();
    expect(screen.getByText(/You skipped revision 1/)).toBeTruthy();
    const select = screen.getByLabelText("Dialect") as HTMLSelectElement;
    expect([...select.options].map((o) => o.value)).toEqual(["coast", "standard"]);
    expect(select.value).toBe("standard");
  });

  it("has no axe violations", async () => {
    const { container } = render(<TaskCard detail={detail("choose_meaning")} busy={false} onDecide={onDecide} />);
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});

describe("TaskCard: decisions and keys", () => {
  it("A approves with the dialect; S skips", () => {
    render(<TaskCard detail={detail("choose_meaning")} busy={false} onDecide={onDecide} />);
    key("a");
    expect(onDecide).toHaveBeenLastCalledWith({ decision: "approve", dialect: "standard", reasons: [] });
    key("S");
    expect(onDecide).toHaveBeenLastCalledWith({ decision: "skip", dialect: "standard", reasons: [] });
  });

  it("keys don't fire while typing in a field, or while busy", () => {
    const { rerender } = render(<TaskCard detail={detail("choose_meaning")} busy={false} onDecide={onDecide} />);
    openEditor();
    const explanation = screen.getByLabelText("Explanation for learners");
    key("a", explanation);
    key("s", screen.getByLabelText("Option 1"));
    key("r", screen.getByLabelText("Dialect"));
    expect(onDecide).not.toHaveBeenCalled();
    // A focused checkbox isn't typing.
    key("a", screen.getByRole("checkbox", { name: "Unnatural" }));
    expect(onDecide).toHaveBeenCalledTimes(1);
    rerender(<TaskCard detail={detail("choose_meaning")} busy onDecide={onDecide} />);
    key("a");
    expect(onDecide).toHaveBeenCalledTimes(1);
  });

  it("reject needs at least one reason", () => {
    render(<TaskCard detail={detail("choose_meaning")} busy={false} onDecide={onDecide} />);
    const reject = screen.getByRole("button", { name: "Reject" });
    expect(reject.hasAttribute("disabled")).toBe(true);
    key("r");
    expect(onDecide).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toBe("Choose at least one reason before rejecting.");

    fireEvent.click(screen.getByRole("checkbox", { name: "Spelling or tilde" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Wrong dialect" }));
    expect(reject.hasAttribute("disabled")).toBe(false);
    act(() => reject.click());
    expect(onDecide).toHaveBeenLastCalledWith({ decision: "reject", dialect: "standard", reasons: ["spelling", "wrong_dialect"] });
  });

  it("E with nothing changed opens the editor instead of sending", () => {
    render(<TaskCard detail={detail("choose_meaning")} busy={false} onDecide={onDecide} />);
    expect(screen.getByRole("button", { name: "Save correction" }).hasAttribute("disabled")).toBe(true);
    key("e");
    expect(onDecide).not.toHaveBeenCalled();
    expect((screen.getByText("Your correction (optional)").closest("details") as HTMLDetailsElement).open).toBe(true);
    expect(screen.getByRole("alert").textContent).toBe("Change something in “Your correction” first.");
  });

  it("a corrected option and correct index send the whole answer, nothing else", () => {
    render(<TaskCard detail={detail("choose_target")} busy={false} onDecide={onDecide} />);
    openEditor();
    fireEvent.change(screen.getByLabelText("Option 3"), { target: { value: " shilingi " } });
    expect(screen.getByRole("button", { name: "Save correction" }).hasAttribute("disabled")).toBe(true);
    fireEvent.change(screen.getByLabelText("Option 1"), { target: { value: "vitunguu saumu" } });
    fireEvent.click(screen.getByRole("radio", { name: "Correct answer: option 1" }));
    act(() => screen.getByRole("button", { name: "Save correction" }).click());
    expect(onDecide).toHaveBeenLastCalledWith({
      decision: "edit",
      dialect: "standard",
      reasons: [],
      correction: { answer: { options: ["vitunguu saumu", "nyanya", "shilingi"], correct: 0 } },
    });
  });

  it("an explanation-only correction sends only the explanation, with E", () => {
    render(<TaskCard detail={detail("choose_meaning")} busy={false} onDecide={onDecide} />);
    openEditor();
    fireEvent.change(screen.getByLabelText("Explanation for learners"), { target: { value: "Tatu means three." } });
    key("e", screen.getByRole("heading", { level: 2 }));
    expect(onDecide).toHaveBeenLastCalledWith({ decision: "edit", dialect: "standard", reasons: [], correction: { explanation: "Tatu means three." } });
  });
});

describe("correctionFrom", () => {
  it("nothing changed → null", () => {
    const item = ITEMS.listen_type!;
    expect(correctionFrom(item, draftFrom(item))).toEqual({ ok: true, correction: null });
  });

  it("listen_type: accepted answers, NFC, other answer keys kept", () => {
    const item = ITEMS.listen_type!;
    const res = correctionFrom(item, { ...draftFrom(item), accepted: "Nataka\n  Ninataka \n\n" });
    expect(res).toEqual({ ok: true, correction: { answer: { accepted: ["Nataka", "Ninataka"], strict_diacritics: false } } });
    const nfd = correctionFrom(item, { ...draftFrom(item), accepted: "Nataka\nNĩ" });
    expect(nfd.ok && nfd.correction?.answer?.accepted).toEqual(["Nataka", "Nĩ"]);
  });

  it("refuses empty or duplicate options and an empty accepted list", () => {
    const choose = ITEMS.choose_meaning!;
    expect(correctionFrom(choose, { ...draftFrom(choose), options: ["three", "", "five", "four"] })).toEqual({ ok: false, error: "Every option needs some text." });
    expect(correctionFrom(choose, { ...draftFrom(choose), options: ["three", "three", "five", "four"] })).toEqual({ ok: false, error: "Two options are the same." });
    const listen = ITEMS.listen_type!;
    expect(correctionFrom(listen, { ...draftFrom(listen), accepted: "  \n" })).toEqual({ ok: false, error: "Add at least one accepted answer." });
  });
});
