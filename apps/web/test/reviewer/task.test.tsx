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

const SEED_PENDING = "Starter-kit draft, written with AI assistance. Not yet checked by a speaker.";

const correctionToggle = () => screen.getByRole("button", { name: "Add a correction" });

function openEditor() {
  act(() => correctionToggle().click());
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
    expect(screen.getByText("No automatic checks recorded.")).toBeTruthy();
    expect(screen.queryByText(/Hand-written/)).toBeNull();
    // The audio slot lives in the proposed-text pane, next to the target text.
    const pane = screen.getByText("Proposed Kiswahili").parentElement!;
    expect(within(pane).getByText("No audio yet.")).toBeTruthy();
    expect(screen.getByText("New content")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Pending review: what does this mean?" })).toBeTruthy();
    expect(screen.getByText("Source: seed-kit")).toBeTruthy();
    expect(screen.getByRole("progressbar", { name: "Approvals: 0 of 2" }).getAttribute("aria-valuenow")).toBe("0");
    expect(screen.getByText("0 of 2")).toBeTruthy();
  });

  it("choose_target: English source, target-language options with lang", () => {
    render(<TaskCard detail={detail("choose_target")} busy={false} onDecide={onDecide} />);
    expect(screen.getByText("tomatoes")).toBeTruthy();
    const options = within(screen.getByRole("list", { name: "Options" })).getAllByRole("listitem");
    expect(options[1]!.textContent).toBe("nyanyaCorrect");
    expect(options[1]!.querySelector("span")?.getAttribute("lang")).toBe("sw");
  });

  it("listen_type: hint, accepted answers and audio with its synthetic label, in the proposed pane", () => {
    render(<TaskCard detail={detail("listen_type")} busy={false} onDecide={onDecide} />);
    expect(within(screen.getByRole("list", { name: "Accepted answers" })).getByText("Nataka").getAttribute("lang")).toBe("sw");
    const pane = screen.getByText("Accepted Kiswahili answers").parentElement!;
    expect(within(pane).getByRole("button", { name: "Play Nataka (synthetic voice)" })).toBeTruthy();
    expect(within(pane).getByText("Synthetic voice")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Audio" })).toBeNull();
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

  it("says back-translation is unavailable (not failed) and that a lead must approve (Nandi)", () => {
    const base = detail("choose_meaning");
    render(
      <TaskCard
        detail={{
          ...base,
          task: { ...base.task, lang: "kln-nandi" },
          provenance: { source: "gen", needs_lead: true },
          checks: { lexicon_coverage: { passed: true }, back_translation: { passed: null, status: "unavailable" } },
        }}
        busy={false}
        onDecide={onDecide}
      />,
    );
    expect(screen.getByText("Back-translation: unavailable for Nandi")).toBeTruthy();
    expect(screen.queryByText(/Back translation: failed/)).toBeNull();
    expect(screen.getByText(/also needs a lead reviewer's approval/)).toBeTruthy();
    expect(screen.queryByText("Needs lead")).toBeNull(); // not repeated as a provenance row
  });

  it("R-10: a long provenance value (prompt template sha256) is cut inside the card, with its title and a Copy button", async () => {
    const sha = "9f2c".repeat(16);
    const writeText = vi.fn(async () => undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    const base = detail("choose_meaning");
    render(<TaskCard detail={{ ...base, provenance: { source: "gen", prompt_template_sha256: sha, run_id: "r1" } }} busy={false} onDecide={onDecide} />);
    const value = document.querySelector("[data-long-value]")!;
    expect(value.textContent).toBe(sha);
    expect(value.getAttribute("title")).toBe(sha);
    expect(screen.getByText("r1", { selector: "dd" })).toBeTruthy(); // short values stay plain
    await act(async () => void fireEvent.click(screen.getByRole("button", { name: "Copy prompt template sha256" })));
    expect(writeText).toHaveBeenCalledWith(sha);
    expect(screen.getByText("Copied")).toBeTruthy();
  });

  it("has no axe violations, with the correction open and as a lead", async () => {
    const { container } = render(<TaskCard detail={detail("choose_meaning")} busy={false} onDecide={onDecide} lead />);
    let results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
    openEditor();
    results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});

describe("TaskCard: provenance (one mapping, lib/trust/provenance.ts)", () => {
  const whereItCameFrom = () => screen.getByRole("heading", { name: "Where it came from" }).parentElement!;

  it("a pending seed-kit item says it's an AI-assisted draft nobody has checked", async () => {
    render(<TaskCard detail={detail("choose_meaning")} busy={false} onDecide={onDecide} />);
    expect(within(whereItCameFrom()).getByText(SEED_PENDING)).toBeTruthy();
    // The word row says where the word came from, without claiming a check the API didn't report.
    const words = screen.getByRole("heading", { name: "Words in this item" }).parentElement!;
    expect(within(words).getByText("Starter-kit draft, written with AI assistance.")).toBeTruthy();
    // The badge explainer uses the same sentence.
    act(() => screen.getByRole("button", { name: "Pending review: what does this mean?" }).click());
    expect(within(await screen.findByRole("dialog")).getByText(SEED_PENDING)).toBeTruthy();
  });

  it("owner-sourced content is the only thing called hand-written", () => {
    const base = detail("choose_meaning");
    render(
      <TaskCard
        detail={{ ...base, item: { ...base.item, origin: "person" }, lexemes: base.lexemes.map((lx) => ({ ...lx, sources: ["owner"], origin: "person" as const })) }}
        busy={false}
        onDecide={onDecide}
      />,
    );
    expect(within(whereItCameFrom()).getByText("Hand-written course content.")).toBeTruthy();
    expect(screen.queryByText(SEED_PENDING)).toBeNull();
  });

  it("no origin from the API reads 'Source not recorded.', never hand-written", () => {
    const base = detail("choose_meaning");
    const item = { ...base.item };
    delete item.origin;
    render(<TaskCard detail={{ ...base, item, lexemes: [] }} busy={false} onDecide={onDecide} />);
    expect(within(whereItCameFrom()).getByText("Source not recorded.")).toBeTruthy();
    expect(screen.queryByText(/Hand-written/)).toBeNull();
  });
});

describe("TaskCard: your correction and lead reviewers", () => {
  it("'+ Add a correction' is a disclosure button with aria-expanded and aria-controls", () => {
    render(<TaskCard detail={detail("listen_type")} busy={false} onDecide={onDecide} />);
    const toggle = correctionToggle();
    expect(toggle.tagName).toBe("BUTTON");
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    const panel = document.getElementById(toggle.getAttribute("aria-controls")!)!;
    expect(panel.hidden).toBe(true);
    expect(screen.queryByRole("group", { name: "Your correction (optional)" })).toBeNull();
    expect(document.querySelector("details, summary")).toBeNull();

    // Keyboard: a real <button> activates on Enter/Space (click); focus stays on it.
    toggle.focus();
    openEditor();
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(panel.hidden).toBe(false);
    expect(screen.getByRole("group", { name: "Your correction (optional)" })).toBe(panel);
    expect(document.activeElement).toBe(toggle);
    // Each field: a real <label> above a standard tk-input.
    const accepted = screen.getByLabelText("Accepted answers, one per line");
    expect(accepted.tagName).toBe("TEXTAREA");
    expect(accepted.classList.contains("tk-input")).toBe(true);
    expect(screen.getByLabelText("Explanation for learners").classList.contains("tk-input")).toBe(true);

    act(() => toggle.click());
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(panel.hidden).toBe(true);
  });

  it("a lead sees that their approval counts as two; others don't", () => {
    const { rerender } = render(<TaskCard detail={detail("choose_meaning")} busy={false} onDecide={onDecide} />);
    expect(screen.queryByText("Lead reviewer: your approval counts as two.")).toBeNull();
    rerender(<TaskCard detail={detail("choose_meaning", { task: { ...detail().task, approvals: 2, approvals_needed: 3 } })} busy={false} onDecide={onDecide} lead />);
    const note = screen.getByText("Lead reviewer: your approval counts as two.");
    expect(screen.getByRole("button", { name: "Approve" }).getAttribute("aria-describedby")).toBe(note.id);
    // The approvals bar uses the server's (lead-weighted) numbers.
    expect(screen.getByRole("progressbar", { name: "Approvals: 2 of 3" }).getAttribute("aria-valuenow")).toBe("2");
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

  it("offers the reviewer-only Agreement / grammar reason (M8-06)", () => {
    render(<TaskCard detail={detail("choose_meaning")} busy={false} onDecide={onDecide} />);
    const group = screen.getByRole("group", { name: "If rejecting, why?" });
    expect(within(group).getAllByRole("checkbox").map((c) => c.parentElement?.textContent)).toEqual([
      "Wrong word",
      "Unnatural",
      "Agreement / grammar",
      "Wrong dialect",
      "Spelling or tilde",
      "Offensive",
      "Audio",
    ]);
    fireEvent.click(within(group).getByRole("checkbox", { name: "Agreement / grammar" }));
    act(() => screen.getByRole("button", { name: "Reject" }).click());
    expect(onDecide).toHaveBeenLastCalledWith({ decision: "reject", dialect: "standard", reasons: ["agreement_grammar"] });
  });

  it("E with nothing changed opens the editor instead of sending", () => {
    render(<TaskCard detail={detail("choose_meaning")} busy={false} onDecide={onDecide} />);
    expect(screen.getByRole("button", { name: "Save correction" }).hasAttribute("disabled")).toBe(true);
    key("e");
    expect(onDecide).not.toHaveBeenCalled();
    expect(correctionToggle().getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("group", { name: "Your correction (optional)" })).toBeTruthy();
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
