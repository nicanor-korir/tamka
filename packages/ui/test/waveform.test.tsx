/** Design pass (2026-11-23): the audio-playing waveform, drawn in CSS by a speaker button with `.is-playing`. */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { SpeakerButton } from "../src";

afterEach(cleanup);
const css = readFileSync(resolve(__dirname, "../tamka.css"), "utf8");

describe("waveform on a playing speaker button", () => {
  it("is just a class on the same button (no extra element, focus stays put)", () => {
    const { rerender } = render(<SpeakerButton text="Chamgei" />);
    const button = screen.getByRole("button", { name: "Play Chamgei" });
    rerender(<SpeakerButton text="Chamgei" className="is-playing" />);
    expect(screen.getByRole("button", { name: "Play Chamgei" })).toBe(button);
    expect(button.className).toContain("is-playing");
  });

  it("draws the three bars in place of the icon, static under reduced motion", () => {
    expect(css).toContain(".tk-icon-btn.is-playing > .tk-ico { display: none; }");
    expect(css).toMatch(/\.tk-icon-btn\.is-playing::after \{[^}]*animation: tk-wave/);
    expect(css).toContain("@media (prefers-reduced-motion: reduce) { .tk-icon-btn.is-playing::after { animation: none !important; } }");
  });
});
