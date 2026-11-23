import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { Banner, ExerciseOption, FeedbackSheet, IconButton, LanguageChip, PathNode, ProgressBar, Sidebar, Switch, TabBar, TrustBadge } from "../src";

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

describe("TrustBadge as a button (M5-01)", () => {
  it("opens its explainer: a real button named by its label, with aria-haspopup and aria-expanded", () => {
    let opened = 0;
    render(<TrustBadge status="pending_review" onOpen={() => opened++} expanded />);
    const button = screen.getByRole("button", { name: "Pending review: what does this mean?" });
    expect(button.getAttribute("type")).toBe("button");
    expect(button.getAttribute("aria-haspopup")).toBe("dialog");
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(button.className).toBe("tk-trust review");
    button.click();
    expect(opened).toBe(1);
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

  it("PathNode links done and current lessons, with an optional bubble", () => {
    render(
      <ol>
        <PathNode as="li" title="Saying hello" status="done" href="/lesson/a" offset={-70} />
        <PathNode as="li" title="Numbers" status="current" href="/lesson/b" bubble="Lesson 2 · 5 min" />
      </ol>,
    );
    const done = screen.getByRole("link", { name: "Saying hello, completed" });
    expect(done.getAttribute("href")).toBe("/lesson/a");
    expect((done.parentElement as HTMLElement).style.getPropertyValue("--x")).toBe("-70");
    expect(screen.getByRole("link", { name: "Numbers, start lesson" }).getAttribute("href")).toBe("/lesson/b");
    expect(screen.getByText("Lesson 2 · 5 min")).toBeTruthy();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("a locked PathNode with a handler is a working button that points at its explanation", () => {
    render(<PathNode title="Numbers" status="locked" onOpen={() => undefined} explanationId="why" expanded />);
    const node = screen.getByRole("button", { name: "Numbers, locked" });
    expect(node.getAttribute("aria-disabled")).toBeNull();
    expect(node.getAttribute("aria-expanded")).toBe("true");
    expect(node.getAttribute("aria-controls")).toBe("why");
    expect(node.getAttribute("aria-describedby")).toBe("why");
  });

  it("navigation shows unbuilt routes as text with a Soon tag, not links", () => {
    const items = [
      { href: "/learn", label: "Learn", icon: "home", active: true },
      { href: "/review", label: "Review", icon: "clock", soon: true },
    ] as const;
    render(
      <>
        <Sidebar items={[...items]} label="App" />
        <TabBar items={[...items]} label="Tabs" />
      </>,
    );
    const side = screen.getByRole("navigation", { name: "App" });
    expect(within(side).getAllByRole("link").map((a) => a.textContent)).toEqual(["Learn"]);
    expect(within(side).getByText("Soon")).toBeTruthy();
    const tabs = screen.getByRole("navigation", { name: "Tabs" });
    expect(within(tabs).getByRole("link", { name: "Learn" }).getAttribute("aria-current")).toBe("page");
    expect(within(tabs).queryByRole("link", { name: /Review/ })).toBeNull();
  });

  it("the tab bar is phone-only unless it's an inline specimen", () => {
    const items = [{ href: "/learn", label: "Learn", icon: "home" as const }];
    render(
      <>
        <TabBar items={items} label="App tabs" />
        <TabBar inline items={items} label="Specimen" />
      </>,
    );
    expect(screen.getByRole("navigation", { name: "App tabs" }).className).toBe("tk-tabbar");
    expect(screen.getByRole("navigation", { name: "Specimen" }).className).toBe("tk-tabbar is-inline");
  });

  it("Banner errors are alerts", () => {
    render(<Banner tone="error">Microphone is blocked.</Banner>);
    expect(screen.getByRole("alert")).toBeTruthy();
  });
});

describe("Navigation counts (WCAG 2.5.3 label in name)", () => {
  const items = [{ href: "/review", label: "Review", icon: "clock" as const, active: true, count: 3, countLabel: "3 due" }];
  it.each([
    ["TabBar", () => render(<TabBar items={items} label="Tabs" />)],
    ["Sidebar", () => render(<Sidebar items={items} label="App" />)],
  ] as const)("%s: the name contains the visible label and the badge is hidden from it", (_name, mount) => {
    mount();
    const link = screen.getByRole("link", { name: "Review, 3 due" });
    expect(link.getAttribute("aria-label")).toBe("Review, 3 due");
    expect(link.textContent).toBe("Review"); // the number is CSS-drawn, so the visible text is in the name
    const badge = link.querySelector(".tk-count-text");
    expect(badge?.getAttribute("data-count")).toBe("3");
    expect(badge?.getAttribute("aria-hidden")).toBe("true");
  });
});
