import { act, cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { TrustInfo } from "@/components/trust/TrustInfo";
import { asOrigin, provenanceText, type Origin } from "@/lib/trust/provenance";

afterEach(cleanup);

describe("provenanceText: every origin × verified / not verified", () => {
  const table: Array<[Origin, string, string]> = [
    ["person", "Hand-written course content.", "Hand-written course content."],
    [
      "ai_assisted",
      "Starter-kit draft, written with AI assistance. Checked by a native speaker.",
      "Starter-kit draft, written with AI assistance. Not yet checked by a speaker.",
    ],
    ["ai_generated", "Drafted by AI. Checked by a native speaker.", "Drafted by AI. Not yet checked by a speaker."],
    ["unknown", "Source not recorded.", "Source not recorded."],
  ];
  it.each(table)("%s", (origin, verified, notVerified) => {
    expect(provenanceText(origin, "verified")).toBe(verified);
    for (const trust of ["pending_review", "ai_generated", "rejected"]) expect(provenanceText(origin, trust)).toBe(notVerified);
  });

  it("only person-authored content says hand-written", () => {
    for (const origin of ["ai_assisted", "ai_generated", "unknown"] as const) {
      for (const trust of ["verified", "pending_review", undefined]) expect(provenanceText(origin, trust)).not.toMatch(/hand-written/i);
    }
  });

  it("missing or unknown origins are 'Source not recorded.'", () => {
    expect(provenanceText(undefined, "verified")).toBe("Source not recorded.");
    expect(provenanceText(null, "pending_review")).toBe("Source not recorded.");
    expect(asOrigin("seed-kit")).toBe("unknown");
  });

  it("without a trust status it makes no claim about checking", () => {
    expect(provenanceText("ai_assisted")).toBe("Starter-kit draft, written with AI assistance.");
    expect(provenanceText("ai_generated")).toBe("Drafted by AI.");
  });
});

describe("TrustInfo explainer shows the mapped provenance", () => {
  const open = (name: string) => act(() => screen.getByRole("button", { name }).click());

  it("seed-kit pending item (lesson extras, reviews): the owner's sentence", () => {
    render(<TrustInfo status="pending_review" origin="ai_assisted" />);
    open("Pending review: what does this mean?");
    expect(within(screen.getByRole("dialog")).getByText("Starter-kit draft, written with AI assistance. Not yet checked by a speaker.")).toBeTruthy();
  });

  it("verified seed-kit item: checked by a native speaker", () => {
    render(<TrustInfo status="verified" origin="ai_assisted" />);
    open("Native-verified: what does this mean?");
    expect(within(screen.getByRole("dialog")).getByText("Starter-kit draft, written with AI assistance. Checked by a native speaker.")).toBeTruthy();
  });

  it("owner-sourced: hand-written", () => {
    render(<TrustInfo status="verified" origin="person" />);
    open("Native-verified: what does this mean?");
    expect(within(screen.getByRole("dialog")).getByText("Hand-written course content.")).toBeTruthy();
  });
});
