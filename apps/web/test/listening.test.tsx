import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { InvitesPanel } from "@/app/admin/listening/[id]/InvitesPanel";
import { ListeningView } from "@/app/admin/listening/ListeningView";
import { ListenTest } from "@/app/listen/[token]/ListenTest";
import { interval, percent, verdict, type ListeningTestSummary, type ListenPage, type Rate } from "@/lib/listening/api";

const router = { refresh: vi.fn(), push: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const calls: Array<{ url: string; method: string; body?: unknown }> = [];
let reply: (url: string, method: string) => Response;

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  calls.length = 0;
  reply = () => new Response("{}", { status: 404 });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const method = init.method ?? "GET";
      calls.push({ url, method, body: typeof init.body === "string" ? JSON.parse(init.body) : init.body });
      return reply(url, method);
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const noAxe = async (container: HTMLElement) => {
  const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
  expect(results.violations.map((v) => v.id)).toEqual([]);
};

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

const rate = (over: Partial<Rate> = {}): Rate => ({ n: 5, spotted: 3, fooled: 1, unsure: 1, spotted_rate: 0.75, ci_low: 0.3, ci_high: 0.95, ...over });

const TEST: ListeningTestSummary = {
  id: "11111111-1111-4111-8111-111111111111",
  lang: "kln-nandi",
  title: "Voice round 1",
  status: "open",
  created_at: "2026-11-29T10:00:00Z",
  closed_at: null,
  pairs: 2,
  invites: 0,
  active_invites: 0,
  listeners: 0,
};

const PAGE: ListenPage = {
  title: "Voice round 1",
  lang: "kln-nandi",
  expires_at: "2026-12-13T10:00:00Z",
  answered: 0,
  total: 2,
  pairs: [
    { id: "p1", text: "Pair one", a_url: "https://storage.example/a1", b_url: "https://storage.example/b1", picked: null },
    { id: "p2", text: "Pair two", a_url: "https://storage.example/a2", b_url: "https://storage.example/b2", picked: "B" },
  ],
};

describe("listening helpers", () => {
  it("words rates, intervals and what they mean", () => {
    expect(percent(null)).toBe("–");
    expect(percent(0.746)).toBe("75%");
    expect(interval(rate())).toBe("30–95%");
    expect(interval(rate({ ci_low: null, ci_high: null }))).toBe("–");
    expect(verdict(rate({ spotted: 0, fooled: 0 }))).toBe("No answers yet");
    expect(verdict(rate({ ci_low: 0.6 }))).toBe("Listeners can tell which one is real");
    expect(verdict(rate({ ci_high: 0.4 }))).toBe("Listeners pick the synthetic clip as real");
    expect(verdict(rate())).toContain("can't reliably tell");
  });
});

describe("/admin/listening", () => {
  it("lists tests and has no axe violations", async () => {
    const { container } = render(<ListeningView page={{ tests: [TEST], max_mb: 96, max_pairs: 300, max_invites: 10 }} />);
    expect(screen.getByRole("link", { name: "Voice round 1" }).getAttribute("href")).toBe(`/admin/listening/${TEST.id}`);
    expect(screen.getByLabelText(/Listening bundle/)).toBeTruthy();
    await noAxe(container);
  });

  it("creates invite links, shows them once, and revokes", async () => {
    reply = (url) =>
      url.endsWith("/invites")
        ? json({ invites: [{ id: "i1", label: "Listener 1", url: "https://tamka.example/listen/tok", expires_at: "2026-12-13T10:00:00Z" }] })
        : json({});
    const invite = {
      id: "i0",
      label: "Listener 0",
      status: "active" as const,
      created_at: TEST.created_at,
      expires_at: "2026-12-13T10:00:00Z",
      first_seen_at: null,
      answered: 1,
    };
    const { container } = render(<InvitesPanel test={TEST} invites={[invite]} />);
    fireEvent.change(screen.getByLabelText("How many links"), { target: { value: "5" } });
    fireEvent.click(screen.getByRole("button", { name: "Create invite links" }));
    await screen.findByText("https://tamka.example/listen/tok");
    expect(calls.at(-1)).toMatchObject({ url: `/api/v1/admin/listening/${TEST.id}/invites`, method: "POST", body: { count: 5, expires_days: 14 } });
    expect(screen.getByRole("status").textContent).toContain("aren't shown again");
    fireEvent.click(screen.getByRole("button", { name: "Revoke Listener 0" }));
    await waitFor(() => expect(calls.at(-1)?.url).toBe(`/api/v1/admin/listening/${TEST.id}/invites/i0/revoke`));
    await noAxe(container);
  });
});

describe("/listen/[token]", () => {
  it("plays both clips blind and saves each answer", async () => {
    reply = (url, method) => (method === "POST" ? json({ answered: 2, total: 2 }) : json(PAGE));
    const { container } = render(<ListenTest token="tok" />);
    await screen.findByRole("heading", { name: "Voice round 1" });
    expect(screen.getByText("1 of 2 pairs answered")).toBeTruthy();
    const groups = screen.getAllByRole("radiogroup", { name: "Which one is a real person speaking?" });
    expect(groups).toHaveLength(2);
    expect((screen.getAllByRole("radio", { name: "B" })[1] as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getAllByRole("radio", { name: "Not sure" })[0]!);
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("Saved pair 1."));
    expect(calls.at(-1)).toMatchObject({ url: "/api/v1/listen/tok/answers", method: "POST", body: { pair_id: "p1", picked: "unsure" } });
    expect(screen.getByText("2 of 2 pairs answered")).toBeTruthy();
    // Nothing on the page says which recording is real.
    expect(container.textContent).not.toMatch(/correct|wrong|synthetic clip was/i);
    await noAxe(container);
  });

  it("says plainly when a link no longer works", async () => {
    reply = () => json({ error: { code: "invite_not_found", message: "gone" } }, 404);
    render(<ListenTest token="old" />);
    await screen.findByRole("heading", { name: "This link doesn't work" });
  });
});
