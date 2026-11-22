import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { AudioSourceLabel, SpeakerButton } from "../src";

afterEach(cleanup);

describe("AudioSourceLabel", () => {
  it("labels synthetic audio 'Synthetic voice', whatever the speaker field says", () => {
    render(<AudioSourceLabel source="synthetic" speaker="mms-tts-kik@063336ad" />);
    const label = screen.getByText("Synthetic voice");
    expect(label.className).toBe("tk-trust ai");
    expect(label.dataset.audioSource).toBe("synthetic");
    expect(screen.queryByText(/mms-tts/)).toBeNull();
  });

  it("credits the native speaker", () => {
    render(<AudioSourceLabel source="native" speaker="A. Speaker" />);
    const label = screen.getByText("Recorded by A. Speaker");
    expect(label.className).toBe("tk-trust verified");
    expect(label.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("falls back to 'Native speaker' without a credit", () => {
    render(<AudioSourceLabel source="native" speaker=" " />);
    expect(screen.getByText("Native speaker")).toBeTruthy();
  });
});

describe("SpeakerButton", () => {
  it("names synthetic audio in its accessible name", () => {
    render(
      <>
        <SpeakerButton text="Nĩ wega" source="synthetic" />
        <SpeakerButton text="Chamgei" source="native" />
      </>,
    );
    expect(screen.getByRole("button", { name: "Play Nĩ wega (synthetic voice)" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Play Chamgei" })).toBeTruthy();
  });
});
