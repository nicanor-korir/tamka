/**
 * /quality (M6-03) helpers. Numbers only ever come from an eval run; a metric that isn't measured
 * yet says "Not measured yet", never a made-up value.
 */
import type { EvalResult, Quality, Route, Split } from "./types";

export const SPLIT_LABEL: Record<Split, string> = {
  smoke: "Harness check, not a benchmark",
  "public-heldout": "Public held-out set (contamination risk)",
  clean: "Clean held-out set",
};

/** Share of references found in the lexicon a system reads, above which its score is a lookup. */
export const LOOKUP_SHARE = 0.5;

const SYSTEM_LABEL: Record<string, string> = {
  "dict-baseline": "Dictionary lookup (baseline)",
  "nllb-600m-zs": "NLLB-200 600M, zero-shot",
  "llm-fewshot-rag": "LLM few-shot + lexicon RAG",
};

export const systemLabel = (id: string): string => SYSTEM_LABEL[id] ?? id;

// Longest codes first: "kln-nandi" (Nandi) must win over "kln" (Kalenjin, dialect not recorded).
const PAIR_LANGS = ["kln-nandi", "kln", "en", "sw", "ki"];

/** "sw-kln-nandi" → ["sw", "kln-nandi"] (language codes can contain "-"). */
export function splitPair(pair: string): [string, string] {
  for (const src of PAIR_LANGS) {
    if (pair.startsWith(`${src}-`)) return [src, pair.slice(src.length + 1)];
  }
  const [src = pair, ...rest] = pair.split("-");
  return [src, rest.join("-")];
}

/** "en → sw", "sw → kln-nandi" (Nandi), "sw → kln" (Kalenjin, dialect not recorded). */
export function direction(pair: string): string {
  const [src, tgt] = splitPair(pair);
  return `${src} → ${tgt}`;
}

export interface LeaderRow {
  key: string;
  split: Split;
  lang: string; // target language code
  pair: string;
  system: string;
  n: number;
  status: "ok" | "unsupported";
  chrf: number | null;
  ci: [number, number] | null;
  exact: number | null;
  lookup: boolean;
  picked: boolean;
}

/** One row per (split, pair, system), from the chrF++ and exact-match results. */
export function leaderboard(results: EvalResult[], routes: Route[]): LeaderRow[] {
  const rows = new Map<string, LeaderRow>();
  for (const r of results) {
    const key = `${r.split}|${r.lang_pair}|${r.system_id}`;
    const [, lang] = splitPair(r.lang_pair);
    const row =
      rows.get(key) ??
      ({
        key,
        split: r.split,
        lang,
        pair: r.lang_pair,
        system: r.system_id,
        n: r.n,
        status: r.status,
        chrf: null,
        ci: null,
        exact: null,
        lookup: (r.ref_in_lexicon ?? 0) >= LOOKUP_SHARE,
        picked: r.split !== "smoke" && routes.some((x) => x.lang === lang && x.task === r.task && x.system_id === r.system_id),
      } satisfies LeaderRow);
    if (r.status === "unsupported") row.status = "unsupported";
    if (r.metric === "chrf++") {
      row.chrf = r.value;
      row.ci = r.ci;
    } else if (r.metric === "exact") {
      row.exact = r.value;
    }
    rows.set(key, row);
  }
  const splitOrder: Split[] = ["clean", "public-heldout", "smoke"];
  return [...rows.values()].sort(
    (a, b) =>
      splitOrder.indexOf(a.split) - splitOrder.indexOf(b.split) ||
      a.lang.localeCompare(b.lang) ||
      a.pair.localeCompare(b.pair) ||
      (b.chrf ?? -1) - (a.chrf ?? -1) ||
      a.system.localeCompare(b.system),
  );
}

export const fmt1 = (v: number): string => v.toFixed(1);

export function percent(share: number | null): string | null {
  if (share === null) return null;
  const p = share * 100;
  return `${p > 0 && p < 1 ? p.toFixed(1) : Math.round(p)}%`;
}

/** The banner stays until a clean split exists (owner, 2026-11-23). */
export const showPreviewBanner = (q: Quality): boolean => q.headline_split !== "clean";

export function runDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}
