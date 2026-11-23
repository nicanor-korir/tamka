/** Design pass (2026-11-23): the audio-playing waveform and the speaker button that shows it. */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { SpeakerButton, Waveform } from "../src";

afterEach(cleanup);

describe("Waveform", () => {
  it("is three decorative bars, animated only while playing", () => {
    const { container, rerender } = render(<Waveform />);
    const wave = container.querySelector(".tk-wave");
    expect(wave?.getAttribute("aria-hidden")).toBe("true");
    expect(wave?.querySelectorAll("i")).toHaveLength(3);
    expect(wave?.classList.contains("is-playing")).toBe(false);
    rerender(<Waveform playing />);
    expect(container.querySelector(".tk-wave")?.classList.contains("is-playing")).toBe(true);
  });

  it("stops moving under prefers-reduced-motion (CSS)", () => {
    const css = readFileSync(resolve(__dirname, "../tamka.css"), "utf8");
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\) \{ \.tk-wave\.is-playing i \{ animation: none !important; \} \}/);
  });
});

describe("SpeakerButton while playing", () => {
  it("swaps the icon for the waveform and says so in its name", () => {
    const { rerender } = render(<SpeakerButton text="Chamgei" />);
    expect(screen.getByRole("button", { name: "Play Chamgei" }).querySelector(".tk-wave")).toBeNull();
    rerender(<SpeakerButton text="Chamgei" playing />);
    const button = screen.getByRole("button", { name: "Playing Chamgei" });
    expect(button.className).toContain("is-playing");
    expect(button.querySelector(".tk-wave.is-playing")).not.toBeNull();
    rerender(<SpeakerButton text="Habari" source="synthetic" playing />);
    screen.getByRole("button", { name: "Playing Habari (synthetic voice)" });
  });
});
