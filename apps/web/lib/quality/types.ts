/** GET /v1/quality and /v1/evals/runs/{id} (docs/05-API.md → Evals). */

export type Split = "smoke" | "public-heldout" | "clean";

export interface RunInfo {
  id: string;
  created_at: string;
  git_sha: string;
  git_dirty: boolean;
  sets_manifest_sha: string;
}

export interface EvalResult {
  system_id: string;
  lang_pair: string;
  split: Split;
  set: string | null;
  task: string;
  metric: string;
  status: "ok" | "unsupported";
  value: number | null;
  n: number;
  ci: [number, number] | null;
  ref_in_lexicon: number | null;
}

export interface Route {
  lang: string;
  task: string;
  system_id: string;
  run_id: string | null;
}

export interface Quality {
  latest: { run: RunInfo | null; results: EvalResult[]; routes: Route[] };
  headline_split: Split | null;
  kpis: {
    verified_items: number;
    verified_languages: number;
    reported_share_30d: number | null;
    reviewer_agreement_kappa: number | null;
    auto_check_reject_share: number | null;
  };
  /** `verified_items`: the language's verified lesson items (older APIs don't send it). */
  reviewers: { lang: string; name: string; lead: number; regular: number; verified_items?: number }[];
  /** M8-06: null until measured on ≥ 50 reviewed drafts (older APIs don't send it). */
  auto_check_misses?: AutoCheckMisses | null;
  /** P3: AI candidate-word rejection rate per language (older APIs don't send it). */
  candidate_rejection?: CandidateRejection[];
  /**
   * P6: public held-out results, newest per (system, pair, metric) over every run, with the run
   * they come from. Public data: models may have seen it (older APIs don't send it).
   */
  public_heldout?: HeldoutResult[];
  /** P6: the word-knowledge probe per language (older APIs don't send it). */
  word_probe?: WordProbe[];
  /** P6: P3 candidate-word runs from the newest probe record (older APIs don't send it). */
  candidate_runs?: CandidateRun[];
}

export interface HeldoutResult extends EvalResult {
  run_id: string;
  run_created_at: string;
}

export type ProbeVerdictName = "correct" | "partial" | "wrong" | "abstained";

/**
 * P6: the model's English answer for each verified word of a language, scored against the gloss.
 * Counts always; `share` and `ci` (95% Wilson) are null until `n` ≥ `min_n` (20 for now);
 * `target_n` (100) is what `min_n` will be raised to (owner decision 2026-11-24).
 */
export interface WordProbe {
  lang: string;
  name: string;
  run_id: string | null;
  created_at: string | null;
  model: string | null;
  n: number;
  min_n: number;
  target_n: number;
  measured: boolean;
  verdicts: { verdict: ProbeVerdictName; words: number; share: number | null; ci: [number, number] | null }[];
  refusals: number;
  truncated: number;
  labelled: number;
}

/** P6: one P3 candidate-word run: how many words the model proposed for a topic (0 = it abstained). */
export interface CandidateRun {
  run_id: string;
  created_at: string | null;
  lang: string;
  name: string;
  topic: string;
  model: string | null;
  proposed: number;
  accepted: number;
}

/**
 * P3: how often reviewers reject or correct AI candidate words in one language. `decided` is n
 * (verified + rejected); `verified` = `accepted` (as proposed) + `corrected` (verified after a
 * reviewer's correction). `rejection_rate` = `rejected_or_corrected` ÷ `decided` (a corrected word
 * counts as bad, owner decision 2026-11-24). `rejection_rate`, `ci` (95% Wilson) and
 * `rejected_without_reason` are null and `reasons` empty until `decided` ≥ `min_decided` (50).
 */
export interface CandidateRejection {
  lang: string;
  name: string;
  proposed: number;
  decided: number;
  pending: number;
  verified: number;
  accepted: number;
  rejected: number;
  corrected: number;
  rejected_or_corrected: number;
  min_decided: number;
  rejection_rate: number | null;
  ci: [number, number] | null;
  /** Most frequent first; `share` is of the rejected candidates (0 to 1). */
  reasons: { reason: string; words: number; share: number | null }[];
  rejected_without_reason: number | null;
}

/** Reviewer verdicts on generated drafts that passed every automatic check (M8-06). */
export interface AutoCheckMisses {
  report_id: string;
  reviewed: number;
  rejected: number;
  edited: number;
  rejected_without_reason: number;
  /** Most frequent first. `share` is of `reviewed` (0 to 1). */
  reasons: { reason: string; drafts: number; share: number | null; reviewer_only: boolean }[];
}

/** The parts of a run's config /quality shows (model ids and revisions, LLM cost). */
export interface FullRun {
  run: RunInfo;
  config: {
    seed?: number;
    bootstrap_samples?: number;
    systems?: Record<string, { model?: string; revision?: string; cost?: { spent_usd?: number; cap_usd?: number } }>;
  };
  timings_s: Record<string, number> | null;
}
