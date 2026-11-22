/** Theme handling shared by the inline boot script and the ThemeToggle. */

export type Theme = "light" | "dark";

export const THEME_STORAGE_KEY = "tamka-theme";

/**
 * Runs in <head> before first paint so there is no flash of the wrong theme.
 * Order: the learner's saved override, else prefers-color-scheme. While there is no override,
 * it keeps following the OS setting.
 */
export const themeBootScript = `(function(){var d=document.documentElement,k=${JSON.stringify(THEME_STORAGE_KEY)},m=window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)");function saved(){try{var t=localStorage.getItem(k);return t==="light"||t==="dark"?t:null}catch(e){return null}}function apply(){d.setAttribute("data-theme",saved()||(m&&m.matches?"dark":"light"))}apply();if(m&&m.addEventListener){m.addEventListener("change",function(){if(!saved())apply()})}})();`;
