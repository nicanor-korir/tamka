/**
 * M7-03 observability in the browser: the error beacon (inline script in the root layout), the
 * error boundary, and the admin console's Usage and Errors pages.
 */
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ErrorsView } from "@/app/admin/errors/ErrorsView";
import { ADMIN_NAV, AdminShell } from "@/app/admin/AdminShell";
import { UsageView } from "@/app/admin/usage/UsageView";
import RouteError from "@/app/error";
import { barWidth, ms, percent, periodOf, type ErrorsPage, type Usage } from "@/lib/admin/usage";
import { CLIENT_ERRORS_URL, MAX_REPORTS, REPORT_FN, errorBeaconScript, releaseOf } from "@/lib/observability/errorBeacon";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }) }));

type Listener = [string, EventListenerOrEventListenerObject];
const added: Listener[] = [];
const win = window as unknown as Record<string, unknown>;

const blobText = (blob: Blob): Promise<string> =>
  new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.readAsText(blob);
  });

function install(release = "0123456789ab"): ReturnType<typeof vi.fn> {
  const beacon = vi.fn(() => true);
  Object.defineProperty(navigator, "sendBeacon", { value: beacon, configurable: true, writable: true });
  new Function(errorBeaconScript(release))();
  return beacon;
}

async function sent(beacon: ReturnType<typeof vi.fn>): Promise<Array<Record<string, unknown>>> {
  const out = [];
  for (const [url, blob] of beacon.mock.calls as Array<[string, Blob]>) {
    expect(url).toBe(CLIENT_ERRORS_URL);
    expect(blob.type).toBe("application/json");
    out.push(JSON.parse(await blobText(blob)) as Record<string, unknown>);
  }
  return out;
}

const noAxe = async (container: HTMLElement) => {
  const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
  expect(results.violations.map((v) => v.id)).toEqual([]);
};

const fireError = (message: string) => window.dispatchEvent(new ErrorEvent("error", { message }));

beforeEach(() => {
  const original = window.addEventListener.bind(window);
  vi.spyOn(window, "addEventListener").mockImplementation((type: string, fn: EventListenerOrEventListenerObject, opts?: boolean | AddEventListenerOptions) => {
    added.push([type, fn]);
    original(type, fn, opts);
  });
  window.history.pushState({}, "", "/lesson/sw.u01.l01?token=secret-token#item-3");
});

afterEach(() => {
  vi.restoreAllMocks();
  for (const [type, fn] of added.splice(0)) window.removeEventListener(type, fn);
  delete win[REPORT_FN];
  Reflect.deleteProperty(navigator, "sendBeacon");
  vi.unstubAllGlobals();
  cleanup();
});

describe("error beacon (inline script)", () => {
  it("reports an uncaught error as message, route and release only", async () => {
    const beacon = install();
    fireError("Cannot read properties of undefined (reading 'x')");
    const [report] = await sent(beacon);
    expect(report).toEqual({
      kind: "error",
      message: "Cannot read properties of undefined (reading 'x')",
      route: "/lesson/sw.u01.l01", // no query string, no fragment
      release: "0123456789ab",
    });
  });

  it("reports each message once, at most 5 a page, and skips empty and cross-origin errors", async () => {
    const beacon = install();
    fireError("same");
    fireError("same");
    fireError("Script error.");
    for (let i = 0; i < 10; i++) fireError(`error ${i}`);
    const reports = await sent(beacon);
    expect(reports).toHaveLength(MAX_REPORTS);
    expect(reports.map((r) => r.message)).toEqual(["same", "error 0", "error 1", "error 2", "error 3"]);
  });

  it("caps the message, reports rejections and render errors, and falls back to fetch", async () => {
    install();
    Object.defineProperty(navigator, "sendBeacon", { value: undefined, configurable: true, writable: true });
    const fetched: Array<{ url: string; init: RequestInit }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        fetched.push({ url, init });
        return new Response(null, { status: 204 });
      }),
    );
    window.dispatchEvent(Object.assign(new Event("unhandledrejection"), { reason: new Error("x".repeat(400)) }));
    (win[REPORT_FN] as (k: string, m: string) => void)("render", "boundary caught it");
    expect(fetched).toHaveLength(2);
    expect(fetched[0]!.url).toBe(CLIENT_ERRORS_URL);
    expect(fetched[0]!.init.keepalive).toBe(true);
    const first = JSON.parse(String(fetched[0]!.init.body)) as { kind: string; message: string };
    expect(first.kind).toBe("unhandledrejection");
    expect(first.message).toHaveLength(300);
    expect(JSON.parse(String(fetched[1]!.init.body))).toMatchObject({ kind: "render", message: "boundary caught it" });
  });

  it("stamps an id-shaped release only", () => {
    expect(releaseOf("abc1234")).toBe("abc1234");
    expect(releaseOf(undefined)).toBe("dev");
    expect(releaseOf('"</script><script>alert(1)')).toBe("dev");
    expect(errorBeaconScript("</script>")).not.toContain("</script>");
  });
});

describe("<RouteError> (app/error.tsx)", () => {
  it("reports the render error, offers a retry and a way on", async () => {
    const report = vi.fn();
    win[REPORT_FN] = report;
    const reset = vi.fn();
    const { container } = render(<RouteError error={new Error("kaput")} reset={reset} />);
    expect(report).toHaveBeenCalledWith("render", "kaput");
    expect(screen.getByRole("heading", { level: 1, name: "Something went wrong" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(reset).toHaveBeenCalledOnce();
    expect(screen.getByRole("link", { name: "Go to your lessons" }).getAttribute("href")).toBe("/learn");
    await noAxe(container);
  });
});

const usage: Usage = {
  window_days: 7,
  since: "2026-11-17T12:00:00Z",
  until: "2026-11-24T12:00:00Z",
  analytics_enabled: true,
  key_rotation_days: 30,
  totals: {
    lessons_started: 8,
    lessons_completed: 5,
    completion_rate: 0.625,
    answers: 60,
    correct: 51,
    accuracy: 0.85,
    review_sessions: 3,
    cards_reviewed: 24,
    reports: 1,
    reports_per_100_lessons: 20,
    learners: 4,
  },
  by_day: [
    { day: "2026-11-23", started: 2, completed: 1, completion_rate: 0.5 },
    { day: "2026-11-24", started: 6, completed: 4, completion_rate: 0.6667 },
  ],
  by_language: [
    {
      lang: "sw",
      name: "Kiswahili",
      lessons_started: 8,
      lessons_completed: 5,
      completion_rate: 0.625,
      answers: 60,
      accuracy: 0.85,
      review_sessions: 3,
      cards_reviewed: 24,
      reports: 1,
      reports_per_100_lessons: 20,
    },
  ],
  by_lesson: [{ lesson_id: "sw.u01.l01", title: "Greetings", lang: "sw", started: 5, completed: 4, completion_rate: 0.8 }],
  by_item_type: [
    { item_type: "listen_type", context: "lesson", answers: 20, correct: 15, accuracy: 0.75 },
    { item_type: "choose_meaning", context: "review", answers: 10, correct: 10, accuracy: 1 },
  ],
  requests: {
    since: "2026-11-24T08:00:00Z",
    sample_size: 500,
    routes: [{ method: "POST", route: "/v1/attempts", requests: 60, errors_4xx: 2, errors_5xx: 0, p50_ms: 18.2, p95_ms: 61.5, samples: 60 }],
  },
};

describe("usage helpers", () => {
  it("formats shares, bars, latency and the period", () => {
    expect(percent(0.625)).toBe("63%");
    expect(percent(null)).toBe("—");
    expect(barWidth(1.4)).toBe("100%");
    expect(barWidth(null)).toBe("0%");
    expect(ms(4.25)).toBe("4.3 ms");
    expect(ms(182.4)).toBe("182 ms");
    expect(ms(null)).toBe("—");
    expect(periodOf("30")).toBe(30);
    expect(periodOf("365")).toBe(7);
    expect(ADMIN_NAV.map((s) => s.label)).toEqual(expect.arrayContaining(["Usage", "Errors"]));
  });
});

describe("<UsageView>", () => {
  it("shows completion, languages, lessons, exercises and requests in captioned tables", async () => {
    const { container } = render(
      <AdminShell current="usage">
        <UsageView usage={usage} />
      </AdminShell>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Usage" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Usage" }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: "Last 7 days" }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: "Last 30 days" }).getAttribute("href")).toBe("/admin/usage?days=30");
    expect(screen.getByText("completion rate 63%", { exact: false })).toBeTruthy();
    const days = screen.getByRole("table", { name: "Lessons started and completed per day" });
    expect(within(days).getByRole("row", { name: /24 Nov 2026/ }).textContent).toContain("67%");
    const lessons = screen.getByRole("table", { name: "The most started lessons and how many were completed" });
    const row = within(lessons).getByRole("row", { name: /Greetings/ });
    expect(within(row).getAllByRole("cell").map((c) => c.textContent)).toEqual(["Kiswahili", "5", "4", "80%"]);
    const types = screen.getByRole("table", { name: "Answers and accuracy per exercise type, in lessons and reviews" });
    expect(within(types).getByRole("row", { name: /Listen and type/ }).textContent).toContain("75%");
    expect(screen.getByRole("table", { name: "Requests per route" }).textContent).toContain("POST /v1/attempts");
    // Bars repeat the numbers: hidden from assistive tech.
    for (const bar of container.querySelectorAll(".tk-bar")) expect(bar.getAttribute("aria-hidden")).toBe("true");
    await noAxe(container);
  });

  it("says when analytics are off and when a period is empty", () => {
    render(<UsageView usage={{ ...usage, analytics_enabled: false, by_language: [], by_lesson: [], by_item_type: [], requests: { ...usage.requests, routes: [] } }} />);
    expect(screen.getByText(/Product analytics are off/)).toBeTruthy();
    expect(screen.getByText("No lesson started in this period.")).toBeTruthy();
    expect(screen.getByText("No answers in this period.")).toBeTruthy();
  });
});

const errors: ErrorsPage = {
  window_days: 7,
  source: "",
  events: 3,
  limit: 50,
  reporter: "none",
  retention_days: 30,
  groups: [
    {
      fingerprint: "0123456789abcdef",
      source: "web",
      kind: "render",
      message: "Cannot read properties of undefined for [email]",
      route: "/lesson/:id",
      status: null,
      count: 2,
      first_seen: "2026-11-23T10:00:00Z",
      last_seen: "2026-11-24T11:30:00Z",
      releases: ["0123456789ab"],
      last_request_id: null,
    },
    {
      fingerprint: "fedcba9876543210",
      source: "api",
      kind: "RuntimeError",
      message: "boom",
      route: "/v1/attempts",
      status: 500,
      count: 1,
      first_seen: "2026-11-24T09:00:00Z",
      last_seen: "2026-11-24T09:00:00Z",
      releases: [],
      last_request_id: "01JDQ0Z6Y8D6KXG3W0K3T8S2QF",
    },
  ],
};

describe("<ErrorsView>", () => {
  it("lists error groups, newest first, with filters and the no-vendor note", async () => {
    const { container } = render(
      <AdminShell current="errors">
        <ErrorsView page={errors} />
      </AdminShell>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Errors" })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 2, name: "3 errors in 2 groups" })).toBeTruthy();
    expect(screen.getByText(/No error-tracking service is connected/)).toBeTruthy();
    const table = screen.getByRole("table", { name: "Errors grouped by fingerprint, newest first" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((r) => r.getAttribute("data-fingerprint"))).toEqual(["0123456789abcdef", "fedcba9876543210"]);
    expect(rows[0]!.textContent).toContain("Browser");
    expect(rows[0]!.textContent).toContain("0123456");
    expect(rows[1]!.textContent).toContain("01JDQ0Z6Y8D6KXG3W0K3T8S2QF");
    const where = screen.getByRole("navigation", { name: "Where" });
    expect(within(where).getByRole("link", { name: "All" }).getAttribute("aria-current")).toBe("page");
    expect(within(where).getByRole("link", { name: "API" }).getAttribute("href")).toBe("/admin/errors?source=api");
    expect(screen.getByRole("link", { name: "Last 30 days" }).getAttribute("href")).toBe("/admin/errors?days=30");
    await noAxe(container);
  });

  it("says when there are none, and hides the note once a vendor is connected", () => {
    render(<ErrorsView page={{ ...errors, events: 0, groups: [], reporter: "sentry" }} />);
    expect(screen.getByText("No errors in this period.")).toBeTruthy();
    expect(screen.queryByText(/No error-tracking service is connected/)).toBeNull();
  });
});
