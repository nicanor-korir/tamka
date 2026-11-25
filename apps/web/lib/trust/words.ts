/**
 * Word review (R-10; docs/05 → reviewer queue, docs/07 → Reviewing words): the word queue's
 * query, labels and the words that say what a decision does. Only /reviewer/words loads this
 * module (the lesson route never does).
 */
import type { DecisionIn, DecisionOut, RejectReason, TaskSummary, WordInfo, WordSource } from "./types";

export type WordSort = "topic" | "oldest";

/** What the word review shows: one language, optionally one topic and one source, in an order. */
export interface WordQuery {
  lang: string;
  /** "" = every topic; "none" = words without a topic. */
  topic: string;
  /** "" = every source. */
  source: WordSource | "";
  sort: WordSort;
}

/** Words per page (the API allows up to 100). */
export const WORD_PAGE = 50;

export const WORD_SOURCES: WordSource[] = ["ai-candidate", "hollis1909", "suggested", "owner", "seed-kit", "other"];

export const WORD_SOURCE_LABEL: Record<WordSource, string> = {
  "ai-candidate": "AI candidate",
  hollis1909: "Hollis 1909",
  suggested: "Suggested by a reviewer",
  owner: "Owner",
  "seed-kit": "Starter kit",
  other: "Other source",
};

export const SORT_LABEL: Record<WordSort, string> = { topic: "Topic, then A to Z", oldest: "Oldest first" };

const isSource = (v: string): v is WordSource => (WORD_SOURCES as string[]).includes(v);

/** The query from /reviewer/words search params (unknown values fall back to the defaults). */
export function wordQueryFrom(params: Record<string, string | string[] | undefined>, lang: string): WordQuery {
  const one = (k: string) => (typeof params[k] === "string" ? (params[k] as string) : "");
  const topic = one("topic");
  const source = one("source");
  return {
    lang,
    topic: /^[a-z][a-z_]{0,31}$/.test(topic) ? topic : "",
    source: isSource(source) ? source : "",
    sort: one("sort") === "oldest" ? "oldest" : "topic",
  };
}

/** GET /reviewer/queue parameters for a page of the word queue. */
export function wordQueueParams(q: WordQuery, offset = 0, limit = WORD_PAGE): URLSearchParams {
  const p = new URLSearchParams({ kind: "lexeme", sort: q.sort, limit: String(limit) });
  if (q.lang) p.set("lang", q.lang);
  if (q.topic) p.set("topic", q.topic);
  if (q.source) p.set("source", q.source);
  if (offset > 0) p.set("offset", String(offset));
  return p;
}

/** The page's own URL for a query (so a reload keeps the filters). */
export function wordReviewHref(q: WordQuery): string {
  const p = new URLSearchParams();
  if (q.lang) p.set("lang", q.lang);
  if (q.topic) p.set("topic", q.topic);
  if (q.source) p.set("source", q.source);
  if (q.sort !== "topic") p.set("sort", q.sort);
  const s = p.toString();
  return s ? `/reviewer/words?${s}` : "/reviewer/words";
}

/** "Food", "Describing", "No topic". */
export function topicLabel(topic: string | null | undefined): string {
  if (!topic || topic === "none") return "No topic";
  const s = topic.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** "12 of 30 in Food" (the filter's name: topic, else source, else the language). */
export function wordProgress(position: number, total: number, scope: string): string {
  return `${Math.min(position, total)} of ${total} in ${scope}`;
}

/** The fast review's reject reasons, keys 1 to 4 (apps/api tamka/trust/reasons.py → WORD_REVIEW_REASONS). */
export const WORD_REVIEW_REASONS: Array<{ value: RejectReason; label: string; key: string }> = [
  { value: "made_up_word", label: "Not a real word", key: "1" },
  { value: "wrong_meaning", label: "Wrong meaning", key: "2" },
  { value: "spelling", label: "Wrong spelling", key: "3" },
  { value: "other", label: "Other", key: "4" },
];

type Counts = Pick<TaskSummary, "approvals" | "approvals_needed">;

/**
 * What approving would do, under the rules (docs/05 → Decision rules): a lead's approval counts
 * as two; otherwise it's the first of two, or the one that verifies it; an AI candidate that needs
 * a lead (Nandi) stays pending until a lead approves.
 */
export function approveEffect(t: Counts, w: Pick<WordInfo, "needs_lead">, lead: boolean): string {
  if (lead) return "You lead this language: your approval counts as two and verifies the word.";
  const verifies = t.approvals + 1 >= t.approvals_needed;
  if (w.needs_lead)
    return verifies
      ? "Your approval makes two, but a lead must confirm before learners see the word."
      : "Your approval is the first of two; a lead must confirm.";
  return verifies ? "Your approval verifies the word." : "Your approval is the first of two; another reviewer confirms it.";
}

/** The outcome of a decision, said in words for the live region (and the list's state). */
export function wordOutcome(text: string, decision: DecisionIn, out: DecisionOut, needsLead: boolean, reasonLabel = ""): string {
  const word = `“${text}”`;
  switch (decision.decision) {
    case "approve":
      if (out.task_status === "resolved" && out.item_trust === "verified") return `Approved ${word}. It's verified now.`;
      if (needsLead && out.approvals >= out.approvals_needed) return `Approved ${word}: ${out.approvals} of ${out.approvals_needed}, and a lead must confirm it.`;
      return `Approved ${word}: ${out.approvals} of ${out.approvals_needed} approvals.${needsLead ? " A lead must confirm it." : " Another reviewer checks it next."}`;
    case "edit":
      return out.item_trust === "verified"
        ? `Corrected ${word} (revision ${out.item_revision}). It's verified now.`
        : `Corrected ${word} (revision ${out.item_revision}), with your approval: ${out.approvals} of ${out.approvals_needed}.`;
    case "reject":
      return `Rejected ${word}${reasonLabel ? `: ${reasonLabel.toLowerCase()}` : ""}. Learners won't see it.`;
    default:
      return `Skipped ${word}. Another reviewer will see it.`;
  }
}

/** The fields the inline correction edits (strings; "" = none). */
export interface WordEdit {
  text: string;
  gloss_en: string;
  pos: string;
}

const tidy = (s: string): string => s.normalize("NFC").replace(/\s+/g, " ").trim();

/** Only what changed, NFC and trimmed; an error when the word or meaning is empty or nothing changed. */
export function wordEditCorrection(
  before: { text: string; gloss_en: string; pos: string | null },
  edit: WordEdit,
): { ok: true; correction: { text?: string; gloss_en?: string; pos?: string | null } } | { ok: false; error: string } {
  const text = tidy(edit.text);
  const gloss = tidy(edit.gloss_en);
  if (!text) return { ok: false, error: "The word can't be empty." };
  if (!gloss) return { ok: false, error: "The meaning can't be empty." };
  const correction: { text?: string; gloss_en?: string; pos?: string | null } = {};
  if (text !== before.text) correction.text = text;
  if (gloss !== before.gloss_en) correction.gloss_en = gloss;
  if ((edit.pos || null) !== (before.pos ?? null)) correction.pos = edit.pos || null;
  if (Object.keys(correction).length === 0) return { ok: false, error: "Change the word, its meaning or its part of speech first." };
  return { ok: true, correction };
}
