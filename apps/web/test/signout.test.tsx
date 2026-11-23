/**
 * The Sign out button (owner decision 2026-11-23: shared devices). The sign-out logic is mocked:
 * these tests cover the flow, the confirm dialog and its accessibility.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { KEPT_COPY, OFFLINE_COPY, SignOut, UNREACHABLE_COPY } from "@/components/SignOut";
import type { Pending } from "@/lib/offline/signout";

const mocks = vi.hoisted(() => ({
  pending: { answers: 0, completions: 0 } as Pending,
  signOutAndClear: vi.fn(async () => undefined),
}));

vi.mock("@/lib/offline/signout", async (importOriginal) => {
  const mod = await importOriginal<typeof import("@/lib/offline/signout")>();
  return { ...mod, pendingBeforeSignOut: vi.fn(async () => mocks.pending), signOutAndClear: mocks.signOutAndClear };
});

let onLine = true;
beforeEach(() => {
  onLine = true;
  mocks.pending = { answers: 0, completions: 0 };
  mocks.signOutAndClear.mockReset();
  mocks.signOutAndClear.mockImplementation(async () => undefined);
  vi.spyOn(window.navigator, "onLine", "get").mockImplementation(() => onLine);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const button = () => screen.getByRole("button", { name: "Sign out" });
const status = () => screen.getByRole("status");

describe("SignOut", () => {
  it("signs out straight away when nothing waits to sync", async () => {
    const done = vi.fn();
    render(<SignOut onSignedOut={done} />);
    fireEvent.click(button());
    await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
    expect(mocks.signOutAndClear).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(status().textContent).toBe("Signed out.");
  });

  it("asks before discarding unsynced answers; Stay keeps them and returns focus", async () => {
    mocks.pending = { answers: 3, completions: 0 };
    const done = vi.fn();
    render(<SignOut onSignedOut={done} />);
    button().focus();
    fireEvent.click(button());
    const dialog = await screen.findByRole("alertdialog", { name: "Sign out and discard 3 unsynced answers?" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(dialog.getAttribute("aria-describedby")).toBe("signout-desc");
    // Focus starts on the safe choice.
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "Stay signed in" })));
    fireEvent.click(screen.getByRole("button", { name: "Stay signed in" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement).toBe(button());
    expect(status().textContent).toBe(KEPT_COPY);
    expect(mocks.signOutAndClear).not.toHaveBeenCalled();
    expect(done).not.toHaveBeenCalled();
  });

  it("Escape closes the dialog like Stay; Tab stays inside it", async () => {
    mocks.pending = { answers: 1, completions: 0 };
    render(<SignOut onSignedOut={vi.fn()} />);
    fireEvent.click(button());
    const dialog = await screen.findByRole("alertdialog");
    const stay = screen.getByRole("button", { name: "Stay signed in" });
    const discard = screen.getByRole("button", { name: "Sign out and discard" });
    await waitFor(() => expect(document.activeElement).toBe(stay));
    discard.focus();
    fireEvent.keyDown(dialog, { key: "Tab" });
    expect(document.activeElement).toBe(stay);
    fireEvent.keyDown(dialog, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(discard);
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement).toBe(button());
    expect(mocks.signOutAndClear).not.toHaveBeenCalled();
  });

  it("discards and signs out when the learner confirms", async () => {
    mocks.pending = { answers: 2, completions: 1 };
    const done = vi.fn();
    render(<SignOut onSignedOut={done} />);
    fireEvent.click(button());
    await screen.findByRole("alertdialog", { name: "Sign out and discard 2 unsynced answers and 1 lesson result?" });
    fireEvent.click(screen.getByRole("button", { name: "Sign out and discard" }));
    await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
    expect(mocks.signOutAndClear).toHaveBeenCalledTimes(1);
  });

  it("offline: says so and does nothing", async () => {
    onLine = false;
    const done = vi.fn();
    render(<SignOut onSignedOut={done} />);
    await act(async () => {
      fireEvent.click(button());
    });
    expect(status().textContent).toBe(OFFLINE_COPY);
    expect(mocks.signOutAndClear).not.toHaveBeenCalled();
    expect(done).not.toHaveBeenCalled();
  });

  it("server unreachable: stays signed in, nothing deleted, says so", async () => {
    mocks.signOutAndClear.mockImplementation(async () => {
      throw new TypeError("Failed to fetch");
    });
    const done = vi.fn();
    render(<SignOut onSignedOut={done} />);
    fireEvent.click(button());
    await waitFor(() => expect(status().textContent).toBe(UNREACHABLE_COPY));
    expect(done).not.toHaveBeenCalled();
    expect(button().getAttribute("aria-disabled")).toBeNull();
  });
});
