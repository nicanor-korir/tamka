/**
 * Language catalogue for the marketing and onboarding screens. The API (`GET /v1/languages`) is the
 * source of truth for names and status; FALLBACK_LANGUAGES mirrors content/languages.json so the
 * landing page still renders if the API is down.
 *
 * Target-language samples come only from content/ (verified lexicon entries and unit guidebooks);
 * CLAUDE.md: never invent language content. Coming-soon languages get no sample.
 */
import { LANGUAGE_COLOR_TOKEN, LANGUAGE_TAG, type LanguageCode } from "@tamka/ui";
import type { CSSProperties } from "react";

export type LanguageStatus = "core" | "beta" | "coming_soon";

export interface Language {
  code: string;
  name: string;
  status: LanguageStatus;
  color_token: string;
}

export const FALLBACK_LANGUAGES: Language[] = [
  { code: "sw", name: "Kiswahili", status: "core", color_token: "lang-swahili" },
  { code: "ki", name: "Gĩkũyũ", status: "coming_soon", color_token: "lang-kikuyu" },
  { code: "kln-nandi", name: "Nandi", status: "beta", color_token: "lang-nandi" },
  { code: "sheng", name: "Sheng", status: "coming_soon", color_token: "lang-sheng" },
  { code: "en-KE", name: "Kenyan English", status: "coming_soon", color_token: "lang-english" },
];

/**
 * Greetings from the verified lexicon (sw: Habari yako?, Nandi: Chamgei, Iamunee?). Gĩkũyũ has
 * none while its content waits for native reviewers (owner trust audit, 2026-11-23).
 */
export const GREETING: Partial<Record<string, string>> = {
  sw: "Habari yako?",
  "kln-nandi": "Chamgei! Iamunee?",
};

/** English blurbs for the language cards. */
export const BLURB: Partial<Record<string, string>> = {
  sw: "Kenyan Kiswahili, from greetings to the market.",
  ki: "Tones and tildes taught by ear, not just by spelling.",
  "kln-nandi": "Kalenjin, Nandi variety, with every entry tagged by dialect.",
  sheng: "Nairobi street talk, dated so you never sound out of date.",
  "en-KE": "Local idioms, accent and register for work and daily life.",
};

export const STATUS_LABEL: Record<LanguageStatus, string> = {
  core: "Core course",
  beta: "Beta",
  coming_soon: "Coming soon",
};

export const isAvailable = (lang: Language): boolean => lang.status !== "coming_soon";

const STATUS_ORDER: Record<LanguageStatus, number> = { core: 0, beta: 1, coming_soon: 2 };

/** Available courses first (core, then beta), then coming soon; the API's order within each. */
export function orderLanguages(languages: Language[]): Language[] {
  return languages
    .map((lang, i) => ({ lang, i }))
    .sort((a, b) => STATUS_ORDER[a.lang.status] - STATUS_ORDER[b.lang.status] || a.i - b.i)
    .map(({ lang }) => lang);
}

const isLanguageCode = (code: string): code is LanguageCode => code in LANGUAGE_COLOR_TOKEN;

/** The identity-dot colour for `.tk-lang` (`--c`), from the API's color_token or the known codes. */
export function langColorStyle(code: string, colorToken?: string): CSSProperties {
  const token = colorToken ? `--${colorToken.replace(/^--/, "")}` : isLanguageCode(code) ? LANGUAGE_COLOR_TOKEN[code] : "--line-strong";
  return { "--c": `var(${token})` } as CSSProperties;
}

/**
 * The unit banner's fill (`--f`) for a language: its `lang-*-fill` token, a deeper tint in dark
 * mode with `--on-lang-fill` text (design pass 2026-11-23; contrast tested in packages/ui).
 */
export function langFillStyle(code: string, colorToken?: string): CSSProperties {
  const base = colorToken ? `--${colorToken.replace(/^--/, "")}` : isLanguageCode(code) ? LANGUAGE_COLOR_TOKEN[code] : null;
  return { "--f": base ? `var(${base}-fill)` : "var(--surface-sunken)" } as CSSProperties;
}

/** "A", "A and B", "A, B and C" (the house style has no serial comma). */
export function listOf(names: string[]): string {
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

const NUMBER_WORDS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"];
export const numberWord = (n: number): string => NUMBER_WORDS[n] ?? String(n);

/**
 * What the landing page says is available, from GET /v1/languages (design pass item 2): core and
 * beta courses are named as available, coming-soon languages as "on the way". Never hard-coded.
 */
export function availability(languages: Language[]): { available: Language[]; soon: Language[]; lead: string; heading: string } {
  const ordered = orderLanguages(languages);
  const available = ordered.filter(isAvailable);
  const soon = ordered.filter((l) => !isAvailable(l));
  const names = available.map((l) => (l.status === "beta" ? `${l.name} (beta)` : l.name));
  const now = names.length > 0 ? `Five-minute, voice-first lessons in ${listOf(names)}` : "Five-minute, voice-first lessons are on their way";
  const later = soon.length > 0 && names.length > 0 ? `, with ${listOf(soon.map((l) => l.name))} on the way` : "";
  const heading =
    soon.length === 0
      ? `${numberWord(available.length)} ${available.length === 1 ? "language" : "languages"} to learn`
      : `${numberWord(available.length)} to learn now, ${numberWord(soon.length).toLowerCase()} on the way`;
  return { available, soon, lead: `${now}${later}.`, heading };
}

/** BCP 47 tag for `lang` attributes (sw → sw, ki → ki, kln-nandi → kln). */
export const langTagFor = (code: string): string | undefined => (isLanguageCode(code) ? LANGUAGE_TAG[code] : undefined);
