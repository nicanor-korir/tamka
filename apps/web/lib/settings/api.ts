/**
 * Profile and settings (M8-03; docs/05-API.md → Settings, Your data). Settings live on the server
 * for every session, guest or account (a guest's merge into the account on sign-in); theme and
 * reduce motion also live on the device, so the boot script applies them before first paint.
 */
import { API_BASE, APP_VERSION_HEADER, ApiError, CSRF_COOKIE, asApiError, patchJson, readCookie } from "@/lib/api/client";
import { applyReduceMotion, applyThemeChoice, deviceReduceMotion, deviceThemeChoice, type ThemeChoice } from "@/components/theme";

export const PLAYBACK_RATES = [0.5, 0.75, 1, 1.25, 1.5] as const;
export const DAILY_MINUTES = [5, 10, 15, 20] as const;

/** GET /v1/me/settings → settings: every setting with its default. */
export interface Settings {
  strict_tildes: boolean;
  show_translations: boolean;
  informal_sheng: boolean;
  native_audio_only: boolean;
  playback_rate: number;
  theme: ThemeChoice;
  reduce_motion: boolean;
  /** The course /learn opens (the chosen main course, else the newest); null without a course. */
  main_lang: string | null;
  /** The main course's daily goal in minutes; null without a course. */
  daily_min: number | null;
}

export type SettingsPatch = Partial<Omit<Settings, "daily_min">> & { daily_min?: (typeof DAILY_MINUTES)[number] };

export const DEFAULT_SETTINGS: Settings = {
  strict_tildes: false,
  show_translations: true,
  informal_sheng: false,
  native_audio_only: false,
  playback_rate: 1,
  theme: "system",
  reduce_motion: false,
  main_lang: null,
  daily_min: null,
};

export const patchSettings = async (patch: SettingsPatch): Promise<Settings> =>
  (await patchJson<{ settings: Settings }>("/me/settings", patch)).settings;

/** "1×", "0.75×", "1.25×" */
export const rateLabel = (rate: number): string => `${rate}×`;

/** What the live region says after a save. */
export function savedMessage(patch: SettingsPatch): string {
  const [key, value] = Object.entries(patch)[0] ?? [];
  const onOff = (v: unknown) => (v ? "on" : "off");
  switch (key) {
    case "strict_tildes":
      return `Strict tildes ${onOff(value)}. Saved.`;
    case "show_translations":
      return `Show translations ${onOff(value)}. Saved.`;
    case "native_audio_only":
      return `Native recordings only ${onOff(value)}. Saved.`;
    case "reduce_motion":
      return `Reduce motion ${onOff(value)}. Saved.`;
    case "playback_rate":
      return `Playback speed ${rateLabel(Number(value))}. Saved.`;
    case "theme":
      return `Theme: ${value === "system" ? "system" : value}. Saved.`;
    case "daily_min":
      return `Daily goal: ${value} minutes. Saved.`;
    case "main_lang":
      return "Main course changed. Saved.";
    default:
      return "Saved.";
  }
}

/** Download my data: GET /v1/me/export as a file. Throws ApiError (e.g. 429 rate_limited). */
export async function downloadMyData(): Promise<void> {
  const res = await fetch(`${API_BASE}/me/export`, { credentials: "same-origin", headers: { Accept: "application/json" } });
  if (!res.ok) throw await asApiError(res);
  const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? "tamka-data.json";
  const url = URL.createObjectURL(await res.blob());
  try {
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.append(a);
    a.click();
    a.remove();
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 1_000);
  }
}

export const DELETE_WORD = "delete";

/** POST /v1/me/delete. The server signs this browser out (the cookies go with the account). */
export async function deleteAccount(confirm: string): Promise<void> {
  const res = await fetch(`${API_BASE}/me/delete`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": readCookie(CSRF_COOKIE) ?? "", "X-App-Version": APP_VERSION_HEADER },
    body: JSON.stringify({ confirm }),
  });
  if (!res.ok) throw await asApiError(res);
}

export function settingsErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "rate_limited") return "You've downloaded your data a few times in the last hour. Try again later.";
    if (error.code === "confirmation_required") return `Type “${DELETE_WORD}” to confirm.`;
    if (error.code === "last_admin") return "This is the last admin account. Make someone else an admin before deleting it.";
    if (error.status === 401) return "Your session has ended. Reload the page and sign in again.";
  }
  return "That didn't save. Check your connection and try again.";
}

/**
 * After signing in (auth callback): the account's appearance wins where it has one; where it has
 * none, this device's choice is saved to the account. `stored` is /me's `settings` (only what the
 * learner set). Best effort: a failure leaves the device as it is.
 */
export async function syncAppearanceOnSignIn(stored: Record<string, unknown>, save: (patch: SettingsPatch) => Promise<unknown> = patchSettings): Promise<void> {
  const patch: SettingsPatch = {};
  const theme = stored.theme;
  if (theme === "system" || theme === "light" || theme === "dark") applyThemeChoice(theme);
  else if (deviceThemeChoice() !== "system") patch.theme = deviceThemeChoice();
  if (typeof stored.reduce_motion === "boolean") applyReduceMotion(stored.reduce_motion);
  else if (deviceReduceMotion()) patch.reduce_motion = true;
  if (Object.keys(patch).length > 0) await save(patch).catch(() => undefined);
}
