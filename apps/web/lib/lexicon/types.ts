/** GET /v1/lexicon (docs/05-API.md → Lexicon) and the /lexicon page's query. */
import type { Origin } from "@/lib/trust/provenance";

export interface LexiconEntry {
  id: string;
  lang: string;
  text: string;
  gloss_en: string;
  dialect: string | null;
  register: string;
  trust: "verified" | "pending_review" | "ai_generated" | "rejected";
  /** Where the word came from (lib/trust/provenance.ts). Missing = "unknown". */
  origin?: Origin;
  audio_url?: string;
  audio_source?: "native" | "synthetic";
  tags: string[];
}

export interface LexiconPage {
  items: LexiconEntry[];
  next_cursor: string | null;
}

export interface LexiconQuery {
  q: string;
  /** "" = all languages. */
  lang: string;
  verified: boolean;
}

export const PAGE_SIZE = 24;

type Params = Record<string, string | string[] | undefined>;

/** The last value of a repeated param (the no-JS form sends `verified=false` then, if checked, `verified=true`). */
const last = (v: string | string[] | undefined): string | undefined => (Array.isArray(v) ? v[v.length - 1] : v);

export function parseQuery(params: Params): LexiconQuery {
  return {
    q: (last(params.q) ?? "").trim().slice(0, 200),
    lang: last(params.lang) ?? "",
    verified: last(params.verified) !== "false",
  };
}

/** The page URL for a query (what the form and the chips link to). Defaults are left out. */
export function pageHref(query: LexiconQuery, extra: Record<string, string> = {}): string {
  const p = new URLSearchParams();
  if (query.q) p.set("q", query.q);
  if (query.lang) p.set("lang", query.lang);
  if (!query.verified) p.set("verified", "false");
  for (const [k, v] of Object.entries(extra)) p.set(k, v);
  const s = p.toString();
  return s ? `/lexicon?${s}` : "/lexicon";
}

/** The API path for a query (server: /v1/lexicon…, browser: through /api). */
export function apiPath(query: LexiconQuery, cursor?: string | null): string {
  const p = new URLSearchParams({ limit: String(PAGE_SIZE), verified: String(query.verified) });
  if (query.q) p.set("q", query.q.normalize("NFC"));
  if (query.lang) p.set("lang", query.lang);
  if (cursor) p.set("cursor", cursor);
  return `/lexicon?${p.toString()}`;
}
