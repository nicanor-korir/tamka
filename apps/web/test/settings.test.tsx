/** M8-03 /settings: saves, live announcements, guest and visitor views, theme/motion, delete flow. */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DataRights } from "@/app/settings/DataRights";
import { SettingsPanel, type AccountView } from "@/app/settings/SettingsPanel";
import { MOTION_STORAGE_KEY, THEME_STORAGE_KEY } from "@/components/theme";
import type { CoursePath } from "@/lib/learn/types";
import { DEFAULT_SETTINGS, savedMessage, syncAppearanceOnSignIn, type Settings } from "@/lib/settings/api";
import { courseSummary, learningSince } from "@/lib/settings/view";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));

const calls: Array<{ url: string; method: string; body: unknown; headers: Record<string, string> }> = [];
let respond: (url: string, body: Record<string, unknown>) => Response;

const settings = (over: Partial<Settings> = {}): Settings => ({ ...DEFAULT_SETTINGS, main_lang: "sw", daily_min: 10, ...over });
const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  calls.length = 0;
  respond = (_url, body) => ok({ settings: settings(body as Partial<Settings>) });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const body = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
      calls.push({ url, method: init.method ?? "GET", body, headers: (init.headers ?? {}) as Record<string, string> });
      return respond(url, body);
    }),
  );
  document.documentElement.setAttribute("data-theme", "light");
  document.documentElement.removeAttribute("data-motion");
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  document.cookie = "tamka_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

const user: AccountView = { kind: "user", email: "wanjiru@example.com", reviewer: false, consent: null };
const guest: AccountView = { kind: "guest", email: null, reviewer: false, consent: null };
const courses = [
  { lang: "sw", name: "Kiswahili", summary: "Unit 2 · Market" },
  { lang: "kln-nandi", name: "Nandi", summary: "Unit 1 · Greetings" },
];
const status = () => screen.getAllByRole("status").find((el) => el.className.includes("toast"))!;
const patches = () => calls.filter((c) => c.method === "PATCH");

describe("<SettingsPanel>", () => {
  it("a switch saves at once, with the CSRF header, and says so", async () => {
    render(<SettingsPanel account={user} initial={settings()} courses={courses} />);
    const strict = screen.getByRole("switch", { name: /Strict tildes/ });
    expect((strict as HTMLInputElement).checked).toBe(false);
    fireEvent.click(strict);
    expect((strict as HTMLInputElement).checked).toBe(true);
    await waitFor(() => expect(status().textContent).toBe("Strict tildes on. Saved."));
    expect(patches()).toHaveLength(1);
    expect(patches()[0]).toMatchObject({ url: "/api/v1/me/settings", body: { strict_tildes: true } });
    expect(patches()[0]!.headers["X-CSRF-Token"]).toBe("tok123");
  });

  it("a failed save is undone and explained", async () => {
    respond = () => new Response(JSON.stringify({ error: { code: "internal_error", message: "x" } }), { status: 500 });
    render(<SettingsPanel account={user} initial={settings()} courses={courses} />);
    const native = screen.getByRole("switch", { name: /Native recordings only/ }) as HTMLInputElement;
    fireEvent.click(native);
    await waitFor(() => expect(status().textContent).toBe("That didn't save. Check your connection and try again."));
    expect(native.checked).toBe(false);
  });

  it("daily goal, main course and playback speed", async () => {
    render(<SettingsPanel account={user} initial={settings()} courses={courses} />);
    const goal = screen.getByRole("radiogroup", { name: "Daily goal" });
    expect((within(goal).getByRole("radio", { name: "10 min" }) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(within(goal).getByRole("radio", { name: "15 min" }));
    await waitFor(() => expect(status().textContent).toBe("Daily goal: 15 minutes. Saved."));
    expect(patches().at(-1)!.body).toEqual({ daily_min: 15 });

    const list = screen.getByRole("list", { name: "Your courses" });
    expect(within(list).getByText(/Unit 2 · Market · main course/)).toBeTruthy();
    expect(within(list).getByRole("link", { name: "Continue Nandi" }).getAttribute("href")).toBe("/learn?lang=kln-nandi");
    fireEvent.click(within(list).getByRole("button", { name: "Make Nandi your main course" }));
    await waitFor(() => expect(patches().at(-1)!.body).toEqual({ main_lang: "kln-nandi" }));

    const speed = screen.getByLabelText("Playback speed") as HTMLInputElement;
    expect(speed.getAttribute("aria-valuetext")).toBe("1×");
    fireEvent.change(speed, { target: { value: "3" } });
    expect(speed.getAttribute("aria-valuetext")).toBe("1.25×");
    await waitFor(() => expect(patches().at(-1)!.body).toEqual({ playback_rate: 1.25 }));
  });

  it("informal Sheng is stored but disabled while Sheng is paused", () => {
    render(<SettingsPanel account={user} initial={settings()} courses={courses} />);
    const sheng = screen.getByRole("switch", { name: /Include informal Sheng/ }) as HTMLInputElement;
    expect(sheng.disabled).toBe(true);
    expect(screen.getByText(/Sheng lessons are paused/)).toBeTruthy();
  });

  it("theme and reduce motion apply to this device at once and are saved to the account", async () => {
    render(<SettingsPanel account={user} initial={settings()} courses={courses} />);
    const theme = screen.getByRole("radiogroup", { name: "Theme" });
    expect((within(theme).getByRole("radio", { name: "System" }) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(within(theme).getByRole("radio", { name: "Dark" }));
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
    expect((within(theme).getByRole("radio", { name: "Dark" }) as HTMLInputElement).checked).toBe(true);
    await waitFor(() => expect(patches().at(-1)!.body).toEqual({ theme: "dark" }));
    fireEvent.click(within(theme).getByRole("radio", { name: "System" }));
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBeNull();

    fireEvent.click(screen.getByRole("switch", { name: /Reduce motion/ }));
    expect(document.documentElement.getAttribute("data-motion")).toBe("reduce");
    expect(localStorage.getItem(MOTION_STORAGE_KEY)).toBe("reduce");
    await waitFor(() => expect(patches().at(-1)!.body).toEqual({ reduce_motion: true }));
  });

  it("a guest: save-progress prompt, their settings, download but no delete", () => {
    render(<SettingsPanel account={guest} initial={settings()} courses={courses} />);
    expect(screen.getByText("You're learning as a guest")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Save progress" }).getAttribute("href")).toBe("/save");
    expect(screen.getByRole("switch", { name: /Strict tildes/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Download/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Delete…" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
  });

  it("no session yet: appearance on this device only, no requests", async () => {
    render(<SettingsPanel account={null} initial={DEFAULT_SETTINGS} courses={[]} />);
    expect(screen.getByRole("link", { name: "Start learning" }).getAttribute("href")).toBe("/start");
    expect(screen.queryByRole("heading", { name: "Learning" })).toBeNull();
    fireEvent.click(within(screen.getByRole("radiogroup", { name: "Theme" })).getByRole("radio", { name: "Dark" }));
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    await waitFor(() => expect(status().textContent).toBe("Theme: dark. Saved on this device."));
    expect(calls).toHaveLength(0);
  });

  it("every section has a heading; no axe violations", async () => {
    const { container } = render(<SettingsPanel account={user} initial={settings()} courses={courses} />);
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Account",
      "Languages",
      "Learning",
      "Audio and voice",
      "Privacy and data",
      "Notifications",
      "Appearance",
    ]);
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});

describe("<DataRights> delete flow", () => {
  it("asks first, needs the word typed, then deletes and leaves", async () => {
    const left = vi.fn();
    respond = () => new Response(null, { status: 204 });
    render(<DataRights kind="user" onDeleted={left} />);
    const open = screen.getByRole("button", { name: "Delete…" });
    fireEvent.click(open);
    const dialog = screen.getByRole("alertdialog", { name: "Delete your account?" });
    expect(document.activeElement?.textContent).toBe("Keep my account");
    const confirm = within(dialog).getByRole("button", { name: "Delete my account" }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    // Escape keeps the account and gives focus back.
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement).toBe(open);
    expect(calls).toHaveLength(0);

    fireEvent.click(open);
    const box = screen.getByLabelText("Type “delete” to confirm");
    fireEvent.change(box, { target: { value: "Delete " } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Delete my account" }));
    });
    await waitFor(() => expect(left).toHaveBeenCalled());
    expect(calls[0]).toMatchObject({ url: "/api/v1/me/delete", method: "POST", body: { confirm: "Delete" } });
    expect(calls[0]!.headers["X-CSRF-Token"]).toBe("tok123");
  });

  it("download: a rate limit is explained", async () => {
    respond = () => new Response(JSON.stringify({ error: { code: "rate_limited", message: "x" } }), { status: 429 });
    render(<DataRights kind="guest" />);
    fireEvent.click(screen.getByRole("button", { name: /Download/ }));
    await waitFor(() => expect(screen.getByText(/downloaded your data a few times/)).toBeTruthy());
    expect(calls[0]).toMatchObject({ url: "/api/v1/me/export", method: "GET" });
  });
});

describe("settings helpers", () => {
  it("sign-in: the account's appearance wins; otherwise this device's is saved to it", async () => {
    const save = vi.fn(async () => undefined);
    localStorage.setItem(THEME_STORAGE_KEY, "light");
    await syncAppearanceOnSignIn({ theme: "dark", reduce_motion: true }, save);
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(document.documentElement.getAttribute("data-motion")).toBe("reduce");
    expect(save).not.toHaveBeenCalled();

    localStorage.clear();
    localStorage.setItem(THEME_STORAGE_KEY, "light");
    await syncAppearanceOnSignIn({}, save);
    expect(save).toHaveBeenCalledWith({ theme: "light" });
  });

  it("course summary and 'learning since'", () => {
    const path = (states: string[][]): CoursePath => ({
      units: states.map((lessons, i) => ({
        id: `sw.u0${i + 1}`,
        title: ["Greetings", "Market"][i]!,
        subtitle: null,
        has_guidebook: false,
        lessons: lessons.map((state, j) => ({ id: `l${j}`, title: "L", state: state as "done", est_minutes: 5 })),
      })),
      stats: { streak_days: 0, xp_week: 0, reviews_due: 0, practised_today: false, minutes_today: 0, goal_met_today: false, daily_min: 10 },
    });
    expect(courseSummary(path([["done"], ["current", "locked"]]))).toBe("Unit 2 · Market");
    expect(courseSummary(path([["done"]]))).toBe("Course finished");
    expect(courseSummary(path([]))).toBe("Lessons on their way");
    expect(learningSince("2026-11-03T10:00:00Z")).toBe("November 2026");
    expect(savedMessage({ playback_rate: 0.75 })).toBe("Playback speed 0.75×. Saved.");
  });
});
