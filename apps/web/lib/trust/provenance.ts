/**
 * Where content came from, in words (CLAUDE.md rule 2; owner design review 2026-11-22). The one
 * mapping used everywhere provenance is shown: the reviewer task card and its word rows, and the
 * trust explainer in lessons, reviews and the lexicon. Only person-authored content says
 * "hand-written"; the API computes `origin` (apps/api tamka/trust/provenance.py).
 */
export type Origin = "person" | "ai_assisted" | "ai_generated" | "unknown";

const ORIGINS: readonly Origin[] = ["person", "ai_assisted", "ai_generated", "unknown"];

/** Anything the API didn't send (or a value this build doesn't know) is "unknown", never "person". */
export const asOrigin = (value: unknown): Origin => (ORIGINS.includes(value as Origin) ? (value as Origin) : "unknown");

/**
 * `trust` is the item's or lexeme's trust status. Without one (e.g. a lexeme whose status the API
 * doesn't send) the text says only where it came from and makes no claim about checking.
 */
export function provenanceText(origin: Origin | null | undefined, trust?: string | null): string {
  const checked = trust == null ? "" : trust === "verified" ? " Checked by a native speaker." : " Not yet checked by a speaker.";
  switch (asOrigin(origin)) {
    case "person":
      return "Hand-written course content.";
    case "ai_assisted":
      return `Starter-kit draft, written with AI assistance.${checked}`;
    case "ai_generated":
      return `Drafted by AI.${checked}`;
    default:
      return "Source not recorded.";
  }
}

/**
 * Who signed a verified item or word, as counts only (owner review 2026-11-23; docs/05-API.md →
 * Trust loop → Checked by). Reviewers are never named: there is no opt-in to being named.
 */
export interface CheckedBy {
  count: number;
  lang: string;
  lang_name: string;
}

/** "Checked by 2 reviewers · Kiswahili speaker"; null when there's nothing to say. */
export function checkedByText(checked: CheckedBy | null | undefined): string | null {
  if (!checked || !(checked.count >= 1)) return null;
  return `Checked by ${checked.count} ${checked.count === 1 ? "reviewer" : "reviewers"} · ${checked.lang_name} speaker`;
}

/**
 * The word card's one-line badge (design pass item 10): "Verified · 1 Nandi speaker", or just
 * "Verified" when no signature is recorded. Counts only, never names.
 */
export function verifiedLine(checked: CheckedBy | null | undefined): string {
  if (!checked || !(checked.count >= 1)) return "Verified";
  return `Verified · ${checked.count} ${checked.lang_name} ${checked.count === 1 ? "speaker" : "speakers"}`;
}
