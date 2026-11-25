/** C-01 (A4): the reviewer's own desk header shows the dialect or area they gave at sign-up. */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ReviewerDesk, myAreas } from "@/app/reviewer/ReviewerDesk";
import type { Queue } from "@/lib/trust/types";

const queue: Queue = { tasks: [], languages: { "kln-nandi": ["standard"], sw: ["standard"] } };

afterEach(() => cleanup());

describe("the reviewer's area (A4)", () => {
  it("is worded per language, and only for the language shown", () => {
    const areas = { "kln-nandi": "Kapsabet", sw: "Mombasa" };
    expect(myAreas(areas, "")).toBe("Your area: Kapsabet (Nandi), Mombasa (Kiswahili)");
    expect(myAreas(areas, "sw")).toBe("Your area: Mombasa (Kiswahili)");
    expect(myAreas({}, "")).toBe("");
  });

  it("shows in the desk header", () => {
    render(<ReviewerDesk queue={queue} lang="kln-nandi" task={null} areas={{ "kln-nandi": "Kapsabet" }} />);
    expect(screen.getByText("Your area: Kapsabet (Nandi)")).toBeTruthy();
    cleanup();
    render(<ReviewerDesk queue={queue} lang="" task={null} />);
    expect(screen.queryByText(/Your area/)).toBeNull();
  });
});
