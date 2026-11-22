/** Domain vocabulary shared by the components. Mirrors content/languages.json and docs/04 (TrustStatus). */

export type LanguageCode = "sw" | "ki" | "kln-nandi" | "sheng" | "en-KE";

export type TrustStatus = "verified" | "pending_review" | "rejected" | "ai_generated";

/** Where a clip's audio came from (`audio_assets.source`, `audio_source` in docs/05 ItemDTO). */
export type AudioSource = "native" | "synthetic";

/** The identity-colour token for each language (`lang-*` in design/tamka.css). */
export const LANGUAGE_COLOR_TOKEN: Record<LanguageCode, string> = {
  sw: "--lang-swahili",
  ki: "--lang-kikuyu",
  "kln-nandi": "--lang-nandi",
  sheng: "--lang-sheng",
  "en-KE": "--lang-english",
};

/**
 * BCP 47 value for the HTML `lang` attribute on target-language text.
 * Sheng has no registered subtag, so it gets none (undefined) rather than a guess.
 */
export const LANGUAGE_TAG: Record<LanguageCode, string | undefined> = {
  sw: "sw",
  ki: "ki",
  "kln-nandi": "kln",
  sheng: undefined,
  "en-KE": "en-KE",
};
