/** Design pass (2026-11-23): the audio-playing waveform, drawn by the speaker button in CSS. */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { SpeakerButton } from "../src";

afterEach(cleanup);
const css = readFileSync(resolve(__dirname, "../tamka.css"), "utf8");

describe("SpeakerButton while playing", () => {
  it("keeps the same button, adds is-playing and says so in its name", () => {
    const { rerender } = render(<SpeakerButton text="Chamgei" />);
    const button = screen.getByRole("button", { name: "Play Chamgei" });
    expect(button.className).not.toContain("is-playing");
    rerender(<SpeakerButton text="Chamgei" playing />);
    // Same element: focus stays on it when playback starts.
    expect(screen.getByRole("button", { name: "Playing Chamgei" })).toBe(button);
    expect(button.className).toContain("is-playing");
    rerender(<SpeakerButton text="Habari" source="synthetic" playing />);
    screen.getByRole("button", { name: "Playing Habari (synthetic voice)" });
  });

  it("draws the three bars in CSS in place of the icon, static under reduced motion", () => {
    expect(css).toContain(".tk-icon-btn.is-playing > .tk-ico { display: none; }");
    expect(css).toMatch(/\.tk-icon-btn\.is-playing::after \{[^}]*animation: tk-wave/);
    expect(css).toContain("@media (prefers-reduced-motion: reduce) { .tk-icon-btn.is-playing::after { animation: none !important; } }");
  });
});
