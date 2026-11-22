/** Wire types for the lesson API (docs/05-API.md → Courses and lessons, Attempts). */

export type ExerciseType = "choose_meaning" | "choose_target" | "listen_type" | "match_pairs" | "speak_compare";

export type ItemTrust = "verified" | "pending_review" | "ai_generated";

export interface Tile {
  id: string;
  text: string;
}

export interface ItemPrompt {
  /** choose_meaning: the target-language text. */
  text?: string;
  /** choose_target: the English text to translate. */
  text_en?: string;
  /** listen_type: an English hint for what the clip means. */
  hint_en?: string;
  /** match_pairs: the instruction, e.g. "Match the pairs". */
  instruction?: string;
  audio?: boolean;
}

export interface ItemDTO {
  id: string;
  revision: number;
  type: ExerciseType;
  prompt: ItemPrompt;
  /** choose_*: shuffled server-side; answer with the index as shown. */
  options?: string[];
  /** match_pairs: opaque tile ids, each side shuffled independently. */
  pairs?: { left: Tile[]; right: Tile[] };
  audio_url?: string;
  audio_source?: "native" | "synthetic";
  audio_status: "not_needed" | "missing" | "ready";
  trust: ItemTrust;
  lexemes: Array<{ id: string }>;
}

export interface LessonInfo {
  id: string;
  unit_id: string;
  lang: string;
  position: number;
  title: string;
  est_minutes: number;
}

export interface LessonPayload {
  lesson: LessonInfo;
  items: ItemDTO[];
}

export type Answer = { choice: number } | { text: string } | { pairs: Array<[string, string]> };

export type Verdict = "correct" | "almost" | "incorrect";

export interface DiffMark {
  /** Position in the *normalized* expected answer (docs/05 → Grading). */
  pos: number;
  expected: string;
  got: string;
}

export interface Lexeme {
  id: string;
  text: string;
  gloss_en: string;
}

export interface AttemptResult {
  verdict: Verdict;
  correct_answer: string | null;
  tip: string | null;
  diff: DiffMark[];
  explanation: string | null;
  lexemes: Lexeme[];
  xp_delta: number;
}

export interface CompleteResult {
  xp: number;
  /** 0–1. */
  accuracy: number;
  duration_ms: number;
  new_words: Array<{ lexeme: Lexeme; next_review_at: string | null }>;
  streak: number | null;
}
