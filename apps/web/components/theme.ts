/** Theme and motion handling shared by the inline boot script, the ThemeToggle and /settings. */

export type Theme = "light" | "dark";
/** The /settings choice: "system" follows the device (no saved override). */
export type ThemeChoice = Theme | "system";

export const THEME_STORAGE_KEY = "tamka-theme";
/** "reduce" when the learner turned on Reduce motion in /settings (M8-03). */
export const MOTION_STORAGE_KEY = "tamka-motion";

/**
 * Runs in <head> before first paint so there is no flash of the wrong theme.
 * Order: the learner's saved override, else prefers-color-scheme. While there is no override,
 * it keeps following the OS setting. It also sets data-motion="reduce" when the learner forced
 * Reduce motion (prefers-reduced-motion is honoured by CSS on its own).
 */
export const themeBootScript = `(function(){var d=document.documentElement,k=${JSON.stringify(THEME_STORAGE_KEY)},mk=${JSON.stringify(MOTION_STORAGE_KEY)},m=window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)");function get(key){try{return localStorage.getItem(key)}catch(e){return null}}function saved(){var t=get(k);return t==="light"||t==="dark"?t:null}function apply(){d.setAttribute("data-theme",saved()||(m&&m.matches?"dark":"light"))}apply();if(get(mk)==="reduce")d.setAttribute("data-motion","reduce");if(m&&m.addEventListener){m.addEventListener("change",function(){if(!saved())apply()})}})();`;

function store(key: string, value: string | null): void {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    // Storage can be unavailable (private mode, blocked site data); the change still applies to this page.
  }
}

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

const systemTheme = (): Theme => (typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light");

/** The device's saved choice ("system" when there is no override). */
export function deviceThemeChoice(): ThemeChoice {
  const t = read(THEME_STORAGE_KEY);
  return t === "light" || t === "dark" ? t : "system";
}

export const deviceReduceMotion = (): boolean => read(MOTION_STORAGE_KEY) === "reduce";

/** Applies and remembers a theme choice on this device, as the boot script would on the next load. */
export function applyThemeChoice(choice: ThemeChoice): void {
  store(THEME_STORAGE_KEY, choice === "system" ? null : choice);
  document.documentElement.setAttribute("data-theme", choice === "system" ? systemTheme() : choice);
}

/** Forces reduced motion on this device (off = follow prefers-reduced-motion). */
export function applyReduceMotion(reduce: boolean): void {
  store(MOTION_STORAGE_KEY, reduce ? "reduce" : null);
  if (reduce) document.documentElement.setAttribute("data-motion", "reduce");
  else document.documentElement.removeAttribute("data-motion");
}
