/**
 * L-02: brand values for static images only (favicons, the app icons, social cards, the manifest).
 * An image file or a manifest can't read CSS variables, so these are the light-theme values of the
 * tokens in design/tokens.json; test/brand.test.ts fails if they drift. Components keep using the
 * CSS variables (var(--murram) and so on), never these.
 */
export const BRAND = {
  surface: "#fbf7f0",
  surfaceRaised: "#ffffff",
  surfaceSunken: "#f2ebdf",
  line: "#e3d9c9",
  ink: "#1d1a16",
  inkMuted: "#5e564b",
  murram: "#b8440f",
  murramDeep: "#8a300a",
  murramSoft: "#f8e1d3",
  onMurram: "#ffffff",
  jacaranda: "#6b4fbb",
  jacarandaSoft: "#ece6fa",
  leaf: "#276b43",
  leafSoft: "#ddf1e3",
} as const;

/** The dark theme's `surface` token, for the dark theme-color (browser chrome). */
export const BRAND_DARK_SURFACE = "#15120e";

/** Which token each BRAND key mirrors (light theme). */
export const BRAND_TOKENS: Record<keyof typeof BRAND, string> = {
  surface: "surface",
  surfaceRaised: "surface-raised",
  surfaceSunken: "surface-sunken",
  line: "line",
  ink: "ink",
  inkMuted: "ink-muted",
  murram: "murram",
  murramDeep: "murram-deep",
  murramSoft: "murram-soft",
  onMurram: "on-murram",
  jacaranda: "jacaranda",
  jacarandaSoft: "jacaranda-soft",
  leaf: "leaf",
  leafSoft: "leaf-soft",
};

/**
 * The waveform mark (components/Logo.tsx): three rounded bars rising left to right, on a 24-unit
 * grid. "Tamka" is Kiswahili for "pronounce"; the bars are a voice getting louder.
 */
export const MARK_BARS = [
  { x: 3, y: 9, width: 4, height: 8 },
  { x: 10, y: 5, width: 4, height: 14 },
  { x: 17, y: 2, width: 4, height: 20 },
] as const;
