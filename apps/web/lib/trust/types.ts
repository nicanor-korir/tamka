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

/**
 * Reviewer reject reasons. `agreement_grammar` is reviewer-only (M8-06): learners can't report it,
 * and /quality counts it on generated drafts that passed every automatic check. `other` is offered
 * only by the fast word review (R-10: not a real word / wrong meaning / wrong spelling / other);
 * the task cards name what's wrong.
 */
export type RejectReason = ReportReason | "agreement_grammar" | WordRejectReason;
/** Word-only reviewer reasons (P3; labels in ./wordReasons, which the lesson bundle doesn't load). */
export type WordRejectReason = "made_up_word" | "wrong_meaning" | "other_language_leak";
export const REJECT_REASONS: Array<{ value: RejectReason; label: string }> = [
  { value: "wrong_word", label: "Wrong word" },
  { value: "unnatural", label: "Unnatural" },
  { value: "agreement_grammar", label: "Agreement / grammar" },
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

export type TaskKind = "new_content" | "learner_report" | "revision" | "lexeme" | "new_lexeme";

/** Word tasks (M7-07): a pending lexeme, or a word a reviewer suggested. */
export const isLexemeKind = (kind: TaskKind): boolean => kind === "lexeme" || kind === "new_lexeme";

export interface TaskSummary {
  id: string;
  kind: TaskKind;
  item_id: string | null;
  /** Set for word tasks (kind lexeme | new_lexeme). */
  lexeme_id?: string | null;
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
  /** Word tasks (R-10): what the word review shows without opening the task. */
  word?: WordInfo | null;
}

/** Where a word came from, as word review groups it (apps/api tamka/trust/words.py). */
export type WordSource = "ai-candidate" | "hollis1909" | "suggested" | "owner" | "seed-kit" | "other";

/** A word task's word (GET /reviewer/queue → tasks[].word, R-10). */
export interface WordInfo {
  revision: number;
  pos: string | null;
  register: string;
  dialect: string | null;
  gloss_sw: string | null;
  notes: string | null;
  trust: string;
  sources: string[];
  source: WordSource;
  /** Its unit topic (content/topics), else an AI candidate's batch topic; null = none. */
  topic: string | null;
  suggested: boolean;
  /** An AI candidate only a lead for the language can verify (P3). */
  needs_lead: boolean;
  /** Lesson items that practise it. */
  used_by: number;
  /** AI candidates: the model's confidence (0 to 1) and the batch. */
  confidence?: number | null;
  run_id?: string | null;
  model?: string | null;
  /** A published source's forms (Hollis 1909). */
  form_short?: string | null;
  variants?: string[];
  /** The clip learners would hear, if any (signed for an hour). */
  audio_url?: string | null;
  audio_source?: "native" | "synthetic" | null;
}

export interface QueueFacet {
  /** A topic ("none" = no topic) or a word source. */
  value: string;
  count: number;
}

export interface Queue {
  tasks: TaskSummary[];
  languages: Record<string, string[]>;
  /** Languages where the signed-in reviewer is a lead (their approval counts as two). */
  leads?: string[];
  /** Tasks matching the filters, on every page (R-10). */
  total?: number;
  offset?: number;
  /** Your open tasks by kind, for the desk's links. */
  counts?: { items: number; words: number };
  /** The word queue only: counts per topic (under `source`) and per source (under `topic`). */
  facets?: { topics: QueueFacet[]; sources: QueueFacet[] } | null;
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

/** Part of speech and register values (content/schema/lexicon.schema.json). */
export const POS_VALUES = ["phrase", "noun", "verb", "adjective", "number", "pronoun", "interjection", "other"] as const;
export type Pos = (typeof POS_VALUES)[number];
export const POS_LABEL: Record<Pos, string> = {
  phrase: "Phrase",
  noun: "Noun",
  verb: "Verb",
  adjective: "Adjective",
  number: "Number",
  pronoun: "Pronoun",
  interjection: "Interjection",
  other: "Other",
};
export type Register = "neutral" | "informal" | "vulgar";
/** "How polite is it?" (design: Suggest a word). */
export const REGISTERS: Array<{ value: Register; label: string }> = [
  { value: "neutral", label: "Fine anywhere" },
  { value: "informal", label: "Casual, among friends" },
  { value: "vulgar", label: "Rude or vulgar" },
];
export const registerLabel = (r: string): string => REGISTERS.find((x) => x.value === r)?.label ?? r;

/** The word a lexeme task is about (GET /reviewer/tasks/{id} → `lexeme`). */
export interface ReviewLexeme {
  id: string;
  lang: string;
  revision: number;
  text: string;
  gloss_en: string;
  gloss_sw: string | null;
  pos: string | null;
  dialect: string | null;
  register: string;
  notes: string | null;
  sources: string[];
  origin?: Origin;
  trust: string;
  checked_by?: CheckedBy | null;
  /** Suggested in the reviewer desk (by another reviewer, or by you if you're a lead for the language). */
  suggested: boolean;
  /** P3: an AI candidate word only a lead for the language can verify (Nandi candidates). */
  needs_lead?: boolean;
}

/** A lesson item that practises the word. */
export interface UsedBy {
  id: string;
  type: ExerciseType;
  preview: string;
  trust: string;
}

/**
 * A reviewer's recording of an item or a word (M7-08, P2; docs/05 → Voice). Stored as Ogg Opus.
 * `url` is signed for an hour.
 */
export interface Recording {
  id: string;
  /** An item recording ... */
  item_id: string | null;
  /** ... or a word recording (P2). */
  lexeme_id?: string | null;
  url: string;
  content_type: string;
  /** The recorder's credit name if they chose credit, else null. */
  speaker: string | null;
  created_at: string;
  /** The item revision it was recorded (or last confirmed) for. */
  item_revision?: number | null;
  /** The word revision, for a word recording. */
  lexeme_revision?: number | null;
  /** Recorded for an earlier version: learners don't hear it until it's confirmed. */
  stale?: boolean;
}

export type ListenStatus = "pending" | "approved" | "rejected";

/** A synthetic draft for a listen check (P2). Learners hear it only once it's approved. */
export interface ListenClip {
  id: string;
  url: string;
  content_type: string;
  /** e.g. "Kakara (KalenjinAI), synthetic". */
  speaker: string | null;
  status: ListenStatus;
  sounds_right: number;
  doesnt_sound_right: number;
  created_at: string;
}

/** The recorder (and listen check) on an item or word card (`voice` on a task, or GET …/voice). */
export interface VoiceInfo {
  target?: "item" | "lexeme";
  target_id?: string | null;
  needs_audio: boolean;
  /** Exactly what to read aloud: the item's audio text, or the word. */
  text: string | null;
  /** You have a current voice consent. */
  consent: boolean;
  recording: Recording | null;
  /** Leads only: other reviewers' recordings made for an earlier version. */
  earlier_version?: Recording[];
  /** The newest synthetic draft, where reviewers may approve synthetic audio (Nandi). */
  listen?: ListenClip | null;
  /** What learners hear now (only from the "Needs audio" endpoints). */
  served?: { url: string; source: "native" | "synthetic"; speaker: string | null } | null;
  /** A word: lesson items that say exactly the word (its recording plays for them too). */
  covers?: number;
}

/** GET /reviewer/needs-audio → one language's counts (P2). */
export interface LanguageAudio {
  lang: string;
  name: string;
  words: number;
  words_native: number;
  items: number;
  items_native: number;
  drafts_to_check: number;
}

/** A verified word or lesson item without native audio (P2 "Needs audio" queue). */
export interface NeedsAudioTarget {
  kind: "item" | "lexeme";
  id: string;
  lang: string;
  text: string;
  gloss_en: string | null;
  covers: number;
  served: "synthetic" | null;
  listen: ListenStatus | null;
}

export interface NeedsAudioPage {
  languages: LanguageAudio[];
  targets: NeedsAudioTarget[];
  total: number;
}

export type AgeRange = "18-24" | "25-34" | "35-44" | "45-54" | "55-64" | "65+";

export interface ConsentIn {
  adult: boolean;
  training: boolean;
  open_dataset: boolean;
  credit: boolean;
  credit_name?: string | null;
  dialect?: string | null;
  age_range?: AgeRange | null;
}

export interface ConsentStatus {
  consent: {
    id: string;
    adult: boolean;
    training: boolean;
    open_dataset: boolean;
    credit: boolean;
    credit_name: string | null;
    dialect: string | null;
    age_range: string | null;
    consent_version: string;
    created_at: string;
  } | null;
  /** Your recordings in Tamka right now. */
  recordings: number;
}

export interface TaskDetail {
  task: TaskSummary;
  /** Null for a word task. */
  item: ReviewItem | null;
  /** Set for a word task. */
  lexeme?: ReviewLexeme | null;
  used_by?: UsedBy[];
  lexemes: Array<{ id: string; text: string; gloss_en: string; dialect: string | null; sources: string[]; origin?: Origin; trust?: string }>;
  provenance: Record<string, unknown>;
  checks: Record<string, unknown>;
  history: Array<{ reviewer: "you" | "another reviewer"; decision: string; dialect: string | null; reasons: string[]; item_revision: number | null; created_at: string }>;
  reports: Array<{ reason: string; details: string | null; created_at: string }>;
  dialects: string[];
  /** The recorder (M7-08; word tasks too, P2). */
  voice?: VoiceInfo | null;
}

export type Decision = "approve" | "edit" | "reject" | "skip";

export interface Correction {
  prompt?: ReviewItem["prompt"];
  answer?: ReviewItem["answer"];
  explanation?: string;
}

/** An item task (the reviewer task card for lesson items). */
export type ItemTaskDetail = TaskDetail & { item: ReviewItem };
export const isItemTask = (d: TaskDetail): d is ItemTaskDetail => d.item != null;

/** A correction to a word (only the changed fields are sent). */
export interface LexemeCorrection {
  text?: string;
  gloss_en?: string;
  pos?: Pos | null;
  dialect?: string | null;
  register?: Register;
  notes?: string | null;
}

export interface DecisionIn {
  decision: Decision;
  dialect?: string;
  correction?: Correction | LexemeCorrection;
  reasons: RejectReason[];
}

export interface DecisionOut {
  /** What `item_trust` / `item_revision` describe: the item, or the word (M7-07). */
  target?: "item" | "lexeme";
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

/** POST /reviewer/lexemes ("Suggest a word", M7-07). */
export interface SuggestionIn {
  lang: string;
  text: string;
  gloss_en: string;
  pos?: Pos;
  dialect?: string;
  register: Register;
  example?: string;
  notes?: string;
}

export interface SuggestionOut {
  lexeme_id: string;
  task_id: string;
  trust: string;
}

/** Field limits, as the API enforces them (apps/api tamka/trust/lexemes.py). */
export const WORD_MAX = 80;
export const MEANING_MAX = 200;
