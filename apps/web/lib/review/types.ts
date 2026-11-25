/** Wire types for reviews (docs/05-API.md → Reviews (FSRS)). */
import type { ItemDTO, Lexeme, PlayerPrefs } from "@/lib/lesson/types";

export type ReviewMode = "mixed" | "listening";
export type Strength = "strong" | "fading" | "weak";
/**
 * FSRS card state. `learning` / `relearning`: short steps right after a lesson or a slip (due
 * within minutes, not forgetting). `review`: graduated; it falls due when recall drops to the
 * target, i.e. it is fading.
 */
export type CardState = "learning" | "review" | "relearning";

/** GET /v1/reviews/session?lang=&mode= */
export interface ReviewSessionPayload {
  items: ItemDTO[];
  /** Signed token with the server's start time; sent back to POST /reviews/complete. */
  review_session_id: string;
  /** The learner's player settings (M8-03). */
  prefs?: PlayerPrefs;
}

/** POST /v1/reviews/complete */
export interface ReviewCompleteResult {
  reviewed: number;
  /** 0–1. */
  accuracy: number;
  duration_ms: number;
  due_now: number;
}

export interface WordMemory {
  lexeme: Lexeme;
  retrievability: number;
  strength: Strength;
  state: CardState;
  due: string;
}

/** GET /v1/reviews/summary?lang= (words weakest first). */
export interface ReviewSummary {
  /** due_fading + due_learning. */
  due_now: number;
  /** Due cards in review state (their recall has dropped to the target). */
  due_fading: number;
  /** Due cards in learning or relearning state. */
  due_learning: number;
  due_tomorrow: number;
  due_week: number;
  words: WordMemory[];
}

/** Learning and relearning cards: what one more good answer now would do. */
export interface Forecast {
  /** The interval a good answer now would earn. */
  interval_days: number;
  due: string;
  /** Predicted chance of recall from now (just practised) to past that due date. */
  curve: Array<{ t: string; r: number }>;
}

/** GET /v1/lexemes/{id}/memory: the "why now" chart. */
export interface LexemeMemory {
  lexeme: Lexeme;
  state: CardState;
  curve: Array<{ t: string; r: number }>;
  reviews: Array<{ at: string; rating: number }>;
  due: string;
  retrievability: number;
  /** Desired retention (the 90% line). */
  target: number;
  /** Null in review state. */
  forecast: Forecast | null;
}
