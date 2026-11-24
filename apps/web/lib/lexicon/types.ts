/** GET /v1/lexicon (docs/05-API.md → Lexicon) and the /lexicon page's query. */
import type { CheckedBy, Origin } from "@/lib/trust/provenance";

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
  /** Part of speech; shown on request, not as a tag. */
  pos?: string | null;
  /** Dialect and register, defaults ("standard", "neutral") left out by the API. */
  tags: string[];
  /** Verified words only (lib/trust/provenance.ts). */
  checked_by?: CheckedBy | null;
  /** One verified lesson item that uses the word in a longer phrase (design pass). */
  example?: WordExample | null;
}

/** A verified item using the word: its target-language text and its English, as the course has them. */
export interface WordExample {
  item_id: string;
  lesson_id: string;
  text: string;
  gloss_en: string | null;
}

/** GET /v1/lexicon/{id}: the word page (design pass item 11). */
export interface WordDetail {
  word: LexiconEntry;
  /** Up to 5 verified items using the word in a longer phrase. */
  examples: WordExample[];
  /** Lessons whose items practise the word, in course order. */
  lessons: Array<{ id: string; title: string; unit_id: string; unit_title: string }>;
  /** The item a report about this word attaches to (POST /reports takes an item). */
  report_item_id: string | null;
  /** The learner's FSRS card for the word (with a session and a card), else null. */
  memory: { strength: "strong" | "fading" | "weak"; retrievability: number; state: "learning" | "review" | "relearning"; due: string } | null;
  /** Credit lines for the published sources the word comes from (docs/06 → Licence register). */
  credits?: string[];
}

export const wordHref = (id: string): string => `/lexicon/${encodeURIComponent(id)}`;

/**
 * The word card's one-line badge (design pass item 10): "Verified · 1 Nandi speaker", or just
 * "Verified" when no signature is recorded. Counts only, never names.
 */
export function verifiedLine(checked: CheckedBy | null | undefined): string {
  if (!checked || !(checked.count >= 1)) return "Verified";
  return `Verified · ${checked.count} ${checked.lang_name} ${checked.count === 1 ? "speaker" : "speakers"}`;
}

/** Results grouped by language, in the order the languages first appear (design pass item 12). */
export function groupByLanguage(items: LexiconEntry[]): Array<{ lang: string; items: Array<{ entry: LexiconEntry; index: number }> }> {
  const groups = new Map<string, Array<{ entry: LexiconEntry; index: number }>>();
  items.forEach((entry, index) => {
    const group = groups.get(entry.lang) ?? [];
    group.push({ entry, index });
    groups.set(entry.lang, group);
  });
  return [...groups].map(([lang, group]) => ({ lang, items: group }));
}

export interface LexiconPage {
  items: LexiconEntry[];
  next_cursor: string | null;
  /** Every word matching the query, across all pages. */
  total?: number;
  /** Visible words per language code, whatever the query; 0 = no lexicon yet ("Soon"). */
  words_by_lang?: Record<string, number>;
}

/** Tags that say nothing on a card (the API leaves them out too; older responses may not). */
const DEFAULT_TAGS = new Set(["standard", "neutral"]);

/**
 * The card's tags: the language name, then the entry's non-default tags, without the part of
 * speech or a dialect that just repeats the language ("nandi" on a Nandi word; design pass).
 */
export function cardTags(entry: LexiconEntry, languageName: string): string[] {
  const same = (t: string) => t.localeCompare(languageName, undefined, { sensitivity: "base" }) === 0;
  const rest = entry.tags.filter((t) => !DEFAULT_TAGS.has(t) && t !== entry.pos && !same(t));
  return [...new Set([languageName, ...rest])];
}

/** "23 words" (exact when the API sends a total; "24+ words" while more pages are unknown). */
export function wordCount(shown: number, total: number | undefined, more: boolean): string {
  const n = total ?? shown;
  const plus = total === undefined && more ? "+" : "";
  return `${n}${plus} ${n === 1 ? "word" : "words"}`;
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
