/**
 * L-02: the app icons and social cards, drawn with next/og (ImageResponse). Server-only: used by
 * app/icon routes, app/apple-icon.tsx, app/**\/opengraph-image.tsx and twitter-image.tsx, so no
 * client JS. Uses the default next/og font (no font file, no network at build).
 */
import { ImageResponse } from "next/og";
import { BRAND, MARK_BARS } from "@/lib/brand";

export const OG_SIZE = { width: 1200, height: 630 } as const;
export const OG_ALT = "Tamka: speak Kenya's languages the way people really talk. Kiswahili, Nandi, Gĩkũyũ (Kikuyu) and Luo, checked by native speakers.";

/** The waveform mark as inline SVG (satori draws <svg>/<rect>). */
function Mark({ size, color }: { size: number; color: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24">
      {MARK_BARS.map((b) => (
        <rect key={b.x} x={b.x} y={b.y} width={b.width} height={b.height} rx={2} fill={color} />
      ))}
    </svg>
  );
}

/**
 * The app icon: murram tile with the white mark. `maskable` fills the whole square (the OS crops
 * it to its own shape) and keeps the mark inside the central 60% safe zone.
 */
export function appIcon(size: number, { maskable = false }: { maskable?: boolean } = {}): ImageResponse {
  const radius = maskable ? 0 : Math.round(size * 0.22);
  const mark = Math.round(size * (maskable ? 0.5 : 0.68));
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          background: BRAND.murram,
          borderRadius: radius,
        }}
      >
        <Mark size={mark} color={BRAND.onMurram} />
      </div>
    ),
    { width: size, height: size },
  );
}

/**
 * The languages pill. Marketing copy by owner decision (2026-11-30): it names the languages Tamka is
 * for, including ones not live yet, and drops "(beta)". The site's own text (titles, descriptions,
 * the landing page) still says only what is live, from GET /v1/languages. NFC, with the tildes.
 */
export const CARD_LANGUAGES = "Kiswahili · Nandi · Gĩkũyũ (Kikuyu) · Luo";

/** Decorative sound wave on the right of the card: bar heights from a fixed pattern. */
const WAVE = [0.3, 0.55, 0.8, 0.5, 1, 0.68, 0.88, 0.45, 0.25];

export function socialCard({ kicker, headline }: { kicker?: string; headline: string }): ImageResponse {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          background: BRAND.surface,
          color: BRAND.ink,
          padding: "56px 72px 64px",
          position: "relative",
        }}
      >
        {/* Warm band along the bottom, like the landing page's CTA strip. */}
        <div style={{ position: "absolute", left: 0, right: 0, bottom: 0, height: 14, background: BRAND.murram, display: "flex" }} />
        <div style={{ display: "flex", flexDirection: "column", justifyContent: "space-between", width: 820, flexShrink: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 18 }}>
            <Mark size={64} color={BRAND.murram} />
            <div style={{ fontSize: 56, letterSpacing: -1.5, color: BRAND.ink }}>tamka</div>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
            {kicker ? <div style={{ fontSize: 28, color: BRAND.murramDeep, letterSpacing: 0.5 }}>{kicker}</div> : null}
            <div style={{ display: "flex", maxWidth: 760, fontSize: kicker ? 54 : 64, lineHeight: 1.1, letterSpacing: -2, color: BRAND.ink }}>{headline}</div>
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "center", maxWidth: 820 }}>
            <div
              style={{
                display: "flex",
                flexShrink: 0,
                whiteSpace: "nowrap",
                fontSize: 26,
                padding: "10px 22px",
                borderRadius: 999,
                background: BRAND.surfaceRaised,
                border: `2px solid ${BRAND.line}`,
                color: BRAND.ink,
              }}
            >
              {CARD_LANGUAGES}
            </div>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 10,
                flexShrink: 0,
                whiteSpace: "nowrap",
                fontSize: 26,
                padding: "10px 22px",
                borderRadius: 999,
                background: BRAND.leafSoft,
                color: BRAND.leaf,
              }}
            >
              <svg width={26} height={26} viewBox="0 0 24 24">
                <path d="M5 12.5l4.5 4.5L19 7.5" stroke={BRAND.leaf} strokeWidth={3} fill="none" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
              Checked by native speakers
            </div>
          </div>
        </div>
        <div style={{ position: "absolute", right: 72, top: 120, height: 380, display: "flex", alignItems: "center", gap: 12 }}>
          {WAVE.map((h, i) => (
            <div
              key={i}
              style={{
                display: "flex",
                width: 14,
                height: Math.round(380 * h),
                borderRadius: 7,
                background: i % 4 === 1 ? BRAND.jacaranda : BRAND.murram,
              }}
            />
          ))}
        </div>
      </div>
    ),
    OG_SIZE,
  );
}

export const HOME_HEADLINE = "Speak Kenya's languages the way people really talk.";

export const QUALITY_CARD = {
  kicker: "How the AI is checked",
  headline: "We measure how well AI handles Kenya's languages.",
  alt: "Tamka model quality: how well each model handles Kenyan languages, measured on frozen test sets.",
} as const;

export const REVIEWERS_CARD = {
  kicker: "Native speakers wanted",
  headline: "Speak it at home? Help check the lessons.",
  alt: "Become a Tamka reviewer: help check lessons in your language.",
} as const;
