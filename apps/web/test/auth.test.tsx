import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AuthCallback, __resetVerifyCache } from "@/app/auth/callback/AuthCallback";
import { SaveProgress } from "@/app/save/SaveProgress";
import { looksLikeEmail, normaliseEmail, safeNext } from "@/lib/auth";

const router = { push: vi.fn(), replace: vi.fn(), back: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

type Handler = (url: string, init: RequestInit) => Response | Promise<Response>;
let handler: Handler;
const calls: Array<{ url: string; init: RequestInit }> = [];

const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const apiError = (status: number, code: string) => json(status, { error: { code, message: code } });

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  calls.length = 0;
  router.push.mockReset();
  router.replace.mockReset();
  router.back.mockReset();
  __resetVerifyCache();
  handler = () => json(204, null);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, init });
      return handler(url, init);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.cookie = "tamka_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("email helpers", () => {
  it("normalises to NFC and trims; checks the shape", () => {
    expect(normaliseEmail("  wanjĩru@example.com ")).toBe("wanjĩru@example.com");
    expect(looksLikeEmail("ana@example.com")).toBe(true);
    expect(looksLikeEmail("ana@example")).toBe(false);
    expect(looksLikeEmail("ana example.com")).toBe(false);
  });
});

describe("<SaveProgress>", () => {
  const email = () => screen.getByLabelText("Email");
  const send = () => screen.getByRole("button", { name: /Send me a link/ });

  it("shows the streak and sends a magic link", async () => {
    const { container } = render(<SaveProgress streak={3} signedInAs={null} />);
    expect(screen.getByRole("heading", { level: 1, name: "Keep your streak going" })).toBeTruthy();
    expect(screen.getByText(/You're on a 3-day streak/)).toBeTruthy();
    expect(screen.queryByText(/phone/i)).toBeNull();
    expect(screen.queryByText(/Google/)).toBeNull();
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);

    fireEvent.change(email(), { target: { value: " ana@example.com " } });
    await act(async () => {
      fireEvent.click(send());
    });
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "Check your email" })).toBeTruthy());
    expect(document.activeElement).toBe(screen.getByRole("heading", { level: 1, name: "Check your email" }));
    expect(screen.getByText("ana@example.com")).toBeTruthy();

    const call = calls.find((c) => c.url === "/api/v1/auth/magic-link")!;
    expect(call.init.method).toBe("POST");
    expect((call.init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("tok123");
    expect(JSON.parse(String(call.init.body))).toEqual({ email: "ana@example.com" });

    fireEvent.click(screen.getByRole("button", { name: "Use a different email" }));
    expect(screen.getByLabelText("Email")).toBeTruthy();
  });

  it("without a streak it asks to save progress; for Log in it says so", () => {
    const { unmount } = render(<SaveProgress streak={0} signedInAs={null} />);
    expect(screen.getByRole("heading", { level: 1, name: "Save your progress" })).toBeTruthy();
    unmount();
    render(<SaveProgress streak={4} signedInAs={null} login />);
    expect(screen.getByRole("heading", { level: 1, name: "Log in to Tamka" })).toBeTruthy();
  });

  it("checks the email before sending", async () => {
    render(<SaveProgress streak={0} signedInAs={null} />);
    fireEvent.change(email(), { target: { value: "ana@" } });
    await act(async () => {
      fireEvent.click(send());
    });
    expect(screen.getByRole("alert").textContent).toContain("Enter an email address");
    expect(email().getAttribute("aria-invalid")).toBe("true");
    expect(calls).toHaveLength(0);
  });

  it("explains rate limits and keeps the form", async () => {
    handler = () => apiError(429, "rate_limited");
    render(<SaveProgress streak={0} signedInAs={null} />);
    fireEvent.change(email(), { target: { value: "ana@example.com" } });
    await act(async () => {
      fireEvent.click(send());
    });
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("asked for a few links already"));
    expect((send() as HTMLButtonElement).disabled).toBe(false);
  });

  it("Maybe later goes back", () => {
    render(<SaveProgress streak={0} signedInAs={null} />);
    fireEvent.click(screen.getByRole("button", { name: "Maybe later" }));
    expect(router.back.mock.calls.length + router.push.mock.calls.length).toBe(1);
    if (router.push.mock.calls.length) expect(router.push).toHaveBeenCalledWith("/learn");
  });

  it("signed-in users see that their progress is saved", () => {
    render(<SaveProgress streak={2} signedInAs="ana@example.com" />);
    expect(screen.getByRole("heading", { level: 1, name: "Your progress is saved" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Continue learning" }).getAttribute("href")).toBe("/learn");
    expect(screen.queryByLabelText("Email")).toBeNull();
  });
});

describe("<AuthCallback>", () => {
  it("verifies the token once (even in Strict Mode), without CSRF, then goes to /learn", async () => {
    handler = (url) => (url === "/api/v1/auth/verify" ? json(200, { user: { id: "u1", email: "ana@example.com" } }) : json(404, {}));
    render(
      <StrictMode>
        <AuthCallback token="tok-abc" />
      </StrictMode>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Signing you in" })).toBeTruthy();
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/learn"));
    const verify = calls.filter((c) => c.url === "/api/v1/auth/verify");
    expect(verify).toHaveLength(1);
    expect(JSON.parse(String(verify[0]!.init.body))).toEqual({ token: "tok-abc" });
    expect((verify[0]!.init.headers as Record<string, string>)["X-CSRF-Token"]).toBeUndefined();
    expect(screen.getByRole("heading", { level: 1, name: "You're signed in" })).toBeTruthy();
  });

  it("P7: a reviewer invitation goes to the reviewer desk's welcome", async () => {
    handler = (url) => (url === "/api/v1/auth/verify" ? json(200, { user: { id: "u1", email: "ana@example.com" } }) : json(404, {}));
    render(<AuthCallback token="tok-invite" next="/reviewer?welcome=1" />);
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/reviewer?welcome=1"));
    expect(screen.getByRole("status").textContent).toBe("Taking you to the reviewer desk…");
  });

  it("only follows `next` to a path on this site", () => {
    expect(safeNext("/reviewer?welcome=1")).toBe("/reviewer?welcome=1");
    expect(safeNext(null)).toBe("/learn");
    expect(safeNext("")).toBe("/learn");
    expect(safeNext("https://evil.example/")).toBe("/learn");
    expect(safeNext("//evil.example/")).toBe("/learn");
    expect(safeNext("/\\evil.example")).toBe("/learn");
    expect(safeNext("/ evil")).toBe("/learn");
    expect(safeNext("javascript:alert(1)")).toBe("/learn");
  });

  it("S-01: a `next` that resolves to another host or hides control characters goes to /learn", () => {
    expect(safeNext("/..//evil.example/")).toBe("/learn");
    expect(safeNext("/./..//evil.example")).toBe("/learn");
    expect(safeNext("/%2e%2e//evil.example")).toBe("/learn");
    expect(safeNext("/\tevil")).toBe("/learn");
    expect(safeNext("/x\u0000y")).toBe("/learn");
    expect(safeNext(`/${"a".repeat(250)}`)).toBe("/learn");
    // Ordinary paths keep their query and hash.
    expect(safeNext("/lesson/sw.u01.l01?from=email#top")).toBe("/lesson/sw.u01.l01?from=email#top");
    expect(safeNext("/reviewer/../learn")).toBe("/learn");
    expect(safeNext("/%2F%2Fevil.example")).toBe("/%2F%2Fevil.example");
  });

  it("an invalid or expired link offers a new one", async () => {
    handler = () => apiError(400, "invalid_token");
    const { container } = render(<AuthCallback token="used" />);
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "This link has expired" })).toBeTruthy());
    expect(screen.getByRole("link", { name: "Send me a new link" }).getAttribute("href")).toBe("/save?intent=login");
    expect(router.replace).not.toHaveBeenCalled();
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });

  it("no token: straight to the expired state, no request", () => {
    render(<AuthCallback token={null} />);
    expect(screen.getByRole("heading", { level: 1, name: "This link has expired" })).toBeTruthy();
    expect(calls).toHaveLength(0);
  });

  it("M8-03: an account scheduled for deletion is offered a restore, then signed in", async () => {
    handler = (url, init) => {
      if (url === "/api/v1/auth/verify") return json(200, { user: { id: "u1", email: "ana@example.com" }, scheduled_deletion: { due_at: "2026-12-24T10:00:00Z" } });
      if (url === "/api/v1/me/restore" && init.method === "POST") return json(200, { user: { id: "u1", email: "ana@example.com" } });
      if (url === "/api/v1/me") return json(200, { settings: {} });
      return json(404, {});
    };
    const { container } = render(<AuthCallback token="tok-restore" />);
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "Restore your account?" })).toBeTruthy());
    expect(document.activeElement?.textContent).toBe("Restore your account?");
    expect(container.textContent).toContain("Your account is scheduled for deletion on 24 December 2026. Restore it?");
    expect(router.replace).not.toHaveBeenCalled();
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Restore my account" }));
    });
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/learn"));
    const restore = calls.find((c) => c.url === "/api/v1/me/restore")!;
    expect(restore.init.method).toBe("POST");
    expect((restore.init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("tok123");
  });

  it("M8-03: 'Keep it scheduled' forgets the offer and leaves; an expired offer is explained", async () => {
    handler = (url, init) => {
      if (url === "/api/v1/auth/verify") return json(200, { user: { id: "u1", email: "ana@example.com" }, scheduled_deletion: { due_at: "2026-12-24T10:00:00Z" } });
      if (url === "/api/v1/me/restore" && init.method === "DELETE") return json(204, null);
      if (url === "/api/v1/me/restore") return apiError(401, "restore_expired");
      return json(404, {});
    };
    render(<AuthCallback token="tok-keep" />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Restore my account" })).toBeTruthy());
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Restore my account" }));
    });
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("That sign-in has expired. Sign in again to restore your account."));
    expect(router.replace).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Keep it scheduled" }));
    });
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/"));
    expect(calls.some((c) => c.url === "/api/v1/me/restore" && c.init.method === "DELETE")).toBe(true);
  });

  it("a network failure can be retried", async () => {
    let first = true;
    handler = () => {
      if (first) {
        first = false;
        throw new TypeError("Failed to fetch");
      }
      return json(200, { user: { id: "u1", email: "ana@example.com" } });
    };
    render(<AuthCallback token="tok-net" />);
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "We couldn't sign you in" })).toBeTruthy());
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    });
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/learn"));
  });
});
