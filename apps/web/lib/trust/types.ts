/** Wire types for the trust loop (docs/05-API.md → Trust loop). */
import type { BadgeTrustStatus } from "@tamka/ui";
import type { ExerciseType } from "@/lib/lesson/types";
import type { CheckedBy, Origin } from "./provenance";

export type ReportReason = "wrong_word" | "unnatural" | "wrong_dialect" | "spelling" | "offensive" | "audio" | "other";

/** Learner-facing labels for POST /reports `reason`, in the order the sheet lists them. */
export const REPORT_REASONS: Array<{ value: ReportReason; label: string }> = [
  { value: "wrong_word", label: "Wrong word or meaning" },
  { value: "unnatural", label: "Sounds unnatural" },
  { value: "wrong_dialect", label: "We say it differently where I'm from" },
  { value: "spelling", label: "Spelling" },
  { value: "audio", label: "Audio problem" },
  { value: "offensive", label: "Offensive or inappropriate" },
  { value: "other", label: "Something else" },
];

export const REPORT_DETAILS_MAX = 500;

/** Reviewer reject reasons (no "other": a reject names what's wrong). */
export type RejectReason = Exclude<ReportReason, "other">;
export const REJECT_REASONS: Array<{ value: RejectReason; label: string }> = [
  { value: "wrong_word", label: "Wrong word" },
  { value: "unnatural", label: "Unnatural" },
  { value: "wrong_dialect", label: "Wrong dialect" },
  { value: "spelling", label: "Spelling or tilde" },
  { value: "offensive", label: "Offensive" },
  { value: "audio", label: "Audio" },
];

export const reasonLabel = (reason: string): string =>
  REPORT_REASONS.find((r) => r.value === reason)?.label ?? REJECT_REASONS.find((r) => r.value === reason)?.label ?? reason;

/** What a report is about, as the report sheet shows it. */
export interface ReportTarget {
  itemId: string;
  /** The item's text as the learner saw it. */
  text: string;
  /** BCP 47 tag when `text` is target-language text; undefined for English. */
  textLang?: string;
  /** English meaning, when known. */
  gloss?: string;
  trust: BadgeTrustStatus;
  /** Course language code (sw, ki, kln-nandi): "Goes to Gĩkũyũ reviewers". */
  lang: string;
}

export interface ReportCreated {
  report_id: string;
  task_id: string;
}

export interface Notification {
  id: string;
  item_id: string;
  reason: string;
  resolution: "kept" | "corrected" | "removed";
  resolved_at: string;
  message: string;
}

export type TaskKind = "new_content" | "learner_report" | "revision";

export interface TaskSummary {
  id: string;
  kind: TaskKind;
  item_id: string | null;
  lang: string;
  priority: number;
  created_at: string;
  reports: number;
  preview: string;
  item_type: ExerciseType | null;
  /** Server-weighted: a lead reviewer's approval counts as two. */
  approvals: number;
  approvals_needed: number;
  origin?: Origin;
  /** Target-language text that names the item (falls back to `preview`). */
  title?: string;
  /** BCP 47 tag for `title` (sw, ki, kln). */
  title_lang?: string;
  /** The English meaning. */
  subtitle_en?: string;
}

export interface Queue {
  tasks: TaskSummary[];
  languages: Record<string, string[]>;
  /** Languages where the signed-in reviewer is a lead (their approval counts as two). */
  leads?: string[];
}

export interface ReviewItem {
  id: string;
  revision: number;
  type: ExerciseType;
  prompt: { text?: string; text_en?: string; hint_en?: string; instruction?: string; audio?: boolean; [k: string]: unknown };
  answer: { options?: string[]; correct?: number; accepted?: string[]; pairs?: Array<[string, string]>; [k: string]: unknown };
  explanation: string | null;
  trust: string;
  audio_url?: string | null;
  audio_source?: "native" | "synthetic" | null;
  origin?: Origin;
  /** Verified items only (lib/trust/provenance.ts). */
  checked_by?: CheckedBy | null;
}

export interface TaskDetail {
  task: TaskSummary;
  item: ReviewItem;
  lexemes: Array<{ id: string; text: string; gloss_en: string; dialect: string | null; sources: string[]; origin?: Origin; trust?: string }>;
  provenance: Record<string, unknown>;
  checks: Record<string, unknown>;
  history: Array<{ reviewer: "you" | "another reviewer"; decision: string; dialect: string | null; reasons: string[]; item_revision: number | null; created_at: string }>;
  reports: Array<{ reason: string; details: string | null; created_at: string }>;
  dialects: string[];
}

export type Decision = "approve" | "edit" | "reject" | "skip";

export interface Correction {
  prompt?: ReviewItem["prompt"];
  answer?: ReviewItem["answer"];
  explanation?: string;
}

export interface DecisionIn {
  decision: Decision;
  dialect?: string;
  correction?: Correction;
  reasons: RejectReason[];
}

export interface DecisionOut {
  task_status: string;
  item_trust: string;
  item_revision: number;
  approvals: number;
  approvals_needed: number;
  new_task_id?: string | null;
}

/** Items in the API can be rejected; badges only exist for what learners can see. */
export const badgeStatus = (trust: string): BadgeTrustStatus =>
  trust === "verified" ? "verified" : trust === "ai_generated" ? "ai_generated" : "pending_review";
