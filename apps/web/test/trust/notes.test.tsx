import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Notes } from "@/components/trust/Notes";
import type { Notification } from "@/lib/trust/types";

const note = (id: string, resolution: Notification["resolution"], message: string): Notification => ({
  id,
  item_id: "sw.u01.l01.i01",
  reason: "unnatural",
  resolution,
  resolved_at: "2026-11-20T10:00:00Z",
  message,
});

const posts: Array<{ url: string; body: unknown }> = [];
beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  posts.length = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      posts.push({ url, body: JSON.parse(String(init.body)) });
      return new Response(null, { status: 204 });
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Notes (M5-04 in-app notes)", () => {
  it("renders nothing without notifications", () => {
    const { container } = render(<Notes notifications={[]} />);
    expect(container.innerHTML).toBe("");
  });

  it("shows each note as a banner; Dismiss hides it and marks it seen", async () => {
    render(
      <Notes
        notifications={[
          note("n1", "kept", "A reviewer checked the item you reported and kept it as it was."),
          note("n2", "corrected", "A reviewer corrected the item you reported. Thank you!"),
        ]}
      />,
    );
    const region = screen.getByRole("region", { name: "Updates on your reports" });
    expect(region.querySelectorAll(".tk-banner")).toHaveLength(2);
    expect(screen.getByText("A reviewer corrected the item you reported. Thank you!").closest(".tk-banner")?.className).toContain("is-success");

    await act(async () => screen.getByRole("button", { name: "Dismiss: A reviewer checked the item you reported and kept it as it was." }).click());
    expect(screen.queryByText("A reviewer checked the item you reported and kept it as it was.")).toBeNull();
    await waitFor(() => expect(posts).toEqual([{ url: "/api/v1/notifications/seen", body: { ids: ["n1"] } }]));
    expect(screen.getByText("A reviewer corrected the item you reported. Thank you!")).toBeTruthy();
  });
});
