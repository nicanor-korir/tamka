/** Per-language display data for the player. Names mirror content/languages.json. */
import { LANGUAGE_TAG, type LanguageCode } from "@tamka/ui";

const NAMES: Record<string, string> = {
  sw: "Kiswahili",
  ki: "Gĩkũyũ",
  "kln-nandi": "Nandi",
  sheng: "Sheng",
  "en-KE": "Kenyan English",
};

export const languageName = (lang: string): string => NAMES[lang] ?? lang;

/** BCP 47 tag for `lang` attributes on target-language text (sw → sw, ki → ki, kln-nandi → kln). */
export const langTag = (lang: string): string | undefined =>
  lang in LANGUAGE_TAG ? LANGUAGE_TAG[lang as LanguageCode] : undefined;

/**
 * Target-language praise. Only phrases that exist in design/SCREENS.md or content/ are used
 * (CLAUDE.md: never invent language content); other languages get plain English.
 * TODO(native reviewer): verified praise for Kiswahili and Nandi.
 */
const PRAISE: Record<string, { text: string; translation: string }> = {
  ki: { text: "Wega mũno!", translation: "Very good." },
};

export const praiseFor = (lang: string): { text: string; translation: string } | null => PRAISE[lang] ?? null;

/** The ĩ/ũ key row only makes sense for languages that write those letters. */
export const usesTildeVowels = (lang: string): boolean => lang === "ki";
