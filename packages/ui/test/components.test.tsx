import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { Banner, ExerciseOption, FeedbackSheet, IconButton, LanguageChip, PathNode, ProgressBar, Switch, TrustBadge } from "../src";

afterEach(cleanup);

describe("TrustBadge", () => {
  it.each([
    ["verified", "Native-verified", "verified"],
    ["pending_review", "Pending review", "review"],
    ["ai_generated", "AI-generated", "ai"],
  ] as const)("renders %s as '%s'", (status, text, cls) => {
    render(<TrustBadge status={status} />);
    const badge = screen.getByText(text);
    expect(badge.className).toBe(`tk-trust ${cls}`);
    expect(badge.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  });
});

describe("Switch", () => {
  it("is a real checkbox exposed as a switch, labelled by its row", () => {
    render(<Switch label="Donate my recordings" description="Off by default" />);
    const sw = screen.getByRole("switch", { name: /Donate my recordings/ });
    expect(sw.tagName).toBe("INPUT");
    expect(sw.getAttribute("type")).toBe("checkbox");
    expect((sw as HTMLInputElement).checked).toBe(false);
  });
});

describe("ExerciseOption", () => {
  it("idle and selected are toggle buttons", () => {
    render(
      <>
        <ExerciseOption keyHint={1}>Good morning</ExerciseOption>
        <ExerciseOption keyHint={2} status="selected">
          Are you well?
        </ExerciseOption>
      </>,
    );
    expect(screen.getByRole("button", { name: /Good morning/ }).getAttribute("aria-pressed")).toBe("false");
    const selected = screen.getByRole("button", { name: /Are you well/ });
    expect(selected.getAttribute("aria-pressed")).toBe("true");
    expect(selected.className).toContain("is-selected");
  });

  it("judged states carry a word, not just colour", () => {
    render(
      <>
        <ExerciseOption keyHint={3} status="correct" lang="ki">
          Nĩ wega
        </ExerciseOption>
        <ExerciseOption keyHint={4} status="incorrect">
          Goodbye
        </ExerciseOption>
      </>,
    );
    const correct = screen.getByRole("button", { name: /Nĩ wega/ });
    expect(correct.className).toContain("is-correct");
    expect(within(correct).getByText("Correct")).toBeTruthy();
    expect(within(correct).getByText("Nĩ wega").getAttribute("lang")).toBe("ki");
    const wrong = screen.getByRole("button", { name: /Goodbye/ });
    expect(wrong.className).toContain("is-incorrect");
    expect(within(wrong).getByText("Not this one")).toBeTruthy();
  });
});

describe("other components", () => {
  it("FeedbackSheet is a status region with a matching action", () => {
    render(<FeedbackSheet result="almost" title="Almost: mind the tilde" actionLabel="Continue" />);
    const sheet = screen.getByRole("status");
    expect(sheet.className).toBe("tk-feedback is-almost");
    expect(within(sheet).getByRole("button", { name: "Continue" }).className).toContain("tk-btn-almost");
    expect(within(sheet).getByRole("heading", { level: 4, name: "Almost: mind the tilde" })).toBeTruthy();
  });

  it("FeedbackSheet takes the heading level that fits the page", () => {
    render(<FeedbackSheet result="correct" title="Correct" actionLabel="Continue" headingLevel={2} />);
    expect(screen.getByRole("heading", { level: 2, name: "Correct" }).className).toBe("tk-feedback-title");
  });

  it("IconButton requires and applies a label", () => {
    render(<IconButton label="Record" icon="mic" voice />);
    expect(screen.getByRole("button", { name: "Record" }).className).toBe("tk-icon-btn is-voice");
  });

  it("LanguageChip sets the language colour token and pressed state", () => {
    render(<LanguageChip lang="ki" name="Gĩkũyũ" pressed />);
    const chip = screen.getByRole("button", { name: "Gĩkũyũ" });
    expect(chip.getAttribute("aria-pressed")).toBe("true");
    expect(chip.style.getPropertyValue("--c")).toBe("var(--lang-kikuyu)");
  });

  it("ProgressBar exposes values; PathNode locks", () => {
    render(
      <>
        <ProgressBar value={3} max={5} />
        <PathNode title="Greetings" status="locked" />
      </>,
    );
    expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("3");
    expect(screen.getByRole("button", { name: "Greetings, locked" }).getAttribute("aria-disabled")).toBe("true");
  });

  it("Banner errors are alerts", () => {
    render(<Banner tone="error">Microphone is blocked.</Banner>);
    expect(screen.getByRole("alert")).toBeTruthy();
  });
});
