/**
 * L-02: site URL, indexing policy and per-page metadata helpers (docs/brand.md → SEO).
 *
 * Both settings are server-only env vars, read when a page renders (and at build time for pages
 * Next prerenders), so the same image can run on staging and production:
 *
 * - `SITE_URL`: the public origin. Makes og:image, canonical links, robots.txt and sitemap.xml
 *   absolute. Falls back to WEB_BASE_URL, then https://tamka.nicanor.xyz (staging).
 * - `SITE_INDEXING`: `on` (default) or `off`. `off` adds `noindex, nofollow` to every page and drops
 *   the sitemap from robots.txt. Staging also sends `X-Robots-Tag: noindex` from Caddy, so it stays
 *   out of search results either way. Link previews (og:*, twitter:*) work in both modes: robots.txt
 *   never blocks the public pages or the image routes, so preview bots can fetch them.
 */
import type { Metadata, MetadataRoute } from "next";

export const SITE_NAME = "Tamka";
export const DEFAULT_SITE_URL = "https://tamka.nicanor.xyz";
export const DEFAULT_TITLE = "Tamka: speak Kenya's languages";
export const DEFAULT_DESCRIPTION =
  "Voice-first lessons in Kenya's languages, starting with Kiswahili and Nandi, checked by native speakers before you see them.";

/**
 * The public origin, without a trailing slash: SITE_URL, else WEB_BASE_URL (the magic-link origin,
 * already set on staging and locally), else the default. A malformed value falls back to the default.
 */
export function siteUrl(env: Record<string, string | undefined> = process.env): string {
  const raw = (env.SITE_URL || env.WEB_BASE_URL || "").trim();
  if (!raw) return DEFAULT_SITE_URL;
  try {
    const url = new URL(raw);
    return url.origin;
  } catch {
    return DEFAULT_SITE_URL;
  }
}

/** Whether search engines may index the site (SITE_INDEXING, default on). */
export function indexingAllowed(env: Record<string, string | undefined> = process.env): boolean {
  return (env.SITE_INDEXING ?? "on").trim().toLowerCase() !== "off";
}

/** Public pages: indexable (unless SITE_INDEXING=off), canonical, in the sitemap. */
export const PUBLIC_PAGES = [
  { path: "/", changeFrequency: "weekly", priority: 1 },
  { path: "/quality", changeFrequency: "weekly", priority: 0.7 },
  { path: "/lexicon", changeFrequency: "weekly", priority: 0.6 },
  { path: "/reviewers/join", changeFrequency: "monthly", priority: 0.6 },
  { path: "/privacy", changeFrequency: "yearly", priority: 0.2 },
  { path: "/terms", changeFrequency: "yearly", priority: 0.2 },
] as const satisfies ReadonlyArray<{ path: string; changeFrequency: MetadataRoute.Sitemap[number]["changeFrequency"]; priority: number }>;

/**
 * Paths crawlers are asked to skip: the learner app, the reviewer and admin desks, sign-in and
 * the API. Each page there also says `noindex` itself (privateMetadata), since robots.txt alone
 * doesn't keep a linked URL out of an index.
 */
export const PRIVATE_PATHS = [
  "/api/",
  "/admin",
  // `$` ends the match: a bare "/reviewer" or "/review" prefix would also block /reviewers/join.
  "/reviewer$",
  "/reviewer/",
  "/auth/",
  "/learn",
  "/lesson/",
  "/review$",
  "/review/",
  "/progress",
  "/settings",
  "/save",
  "/start",
  "/styleguide",
  // R-13: an invited listener's token link.
  "/listen/",
] as const;

export const OPEN_GRAPH_BASE = { type: "website", siteName: SITE_NAME, locale: "en_KE" } as const;

/**
 * Metadata for a public page: its own title and description, and a canonical link. Deliberately no
 * `openGraph`/`twitter`: a page's own would replace the layout's whole object (no deep merge) and
 * drop the inherited og:image; Next copies the page's title and description into them instead.
 */
export function publicMetadata(path: string, title: string, description: string): Metadata {
  return { title, description, alternates: { canonical: path } };
}

/** Metadata for a page behind the learner app, a desk or sign-in: never indexed. */
export function privateMetadata(title: string, extra: Metadata = {}): Metadata {
  return { title, robots: { index: false, follow: false }, ...extra };
}
