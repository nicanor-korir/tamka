/**
 * Reject reasons for a word (P3; apps/api tamka/trust/reasons.py → WORD_CARD_REASONS). Kept out of
 * `types.ts` on purpose: that module is in the lesson route's bundle (the report sheet), and these
 * are only for the reviewer desk and /quality.
 *
 * The first five are the owner's reasons for AI candidate words: made-up word, wrong meaning, wrong
 * dialect, a word from another language, spelling. Every word task offers the same list (a word a
 * reviewer suggested can be made up too). Learners can't report with the word-only codes.
 */
import { REJECT_REASONS, type RejectReason } from "./types";

export const WORD_REJECT_REASONS: Array<{ value: RejectReason; label: string }> = [
  { value: "made_up_word", label: "Made-up word" },
  { value: "wrong_meaning", label: "Wrong meaning" },
  { value: "wrong_dialect", label: "Wrong dialect" },
  { value: "other_language_leak", label: "Another language" },
  { value: "spelling", label: "Spelling" },
  { value: "unnatural", label: "Unnatural" },
  { value: "offensive", label: "Offensive" },
];

const label = (list: Array<{ value: string; label: string }>, code: string) => list.find((r) => r.value === code)?.label;

/** A reject reason on a word: the word labels first, then the item labels, else the code. */
export const wordReasonLabel = (code: string): string => label(WORD_REJECT_REASONS, code) ?? label(REJECT_REASONS, code) ?? code.replace(/_/g, " ");

/** A reject reason on an item: the item labels first, then the word labels, else the code. */
export const rejectReasonLabel = (code: string): string => label(REJECT_REASONS, code) ?? label(WORD_REJECT_REASONS, code) ?? code.replace(/_/g, " ");

/** Provenance of an AI candidate word (`sources` has "ai-candidate"), as the API sends it. */
export interface CandidateProvenance {
  source: "ai-candidate";
  model?: string;
  model_revision?: string;
  topic?: string;
  run_id?: string;
  confidence?: number | null;
  created?: string;
  needs_lead?: boolean;
}

export const isCandidate = (provenance: Record<string, unknown> | undefined): provenance is Record<string, unknown> & CandidateProvenance =>
  provenance?.source === "ai-candidate";
