/** Wire types for reviews (docs/05-API.md → Reviews (FSRS)). */
import type { ItemDTO, Lexeme } from "@/lib/lesson/types";

export type ReviewMode = "mixed" | "listening";
export type Strength = "strong" | "fading" | "weak";

/** GET /v1/reviews/session?lang=&mode= */
export interface ReviewSessionPayload {
  items: ItemDTO[];
  /** Signed token with the server's start time; sent back to POST /reviews/complete. */
  review_session_id: string;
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
  due: string;
}

/** GET /v1/reviews/summary?lang= (words weakest first). */
export interface ReviewSummary {
  due_now: number;
  due_tomorrow: number;
  due_week: number;
  words: WordMemory[];
}

/** GET /v1/lexemes/{id}/memory: the "why now" chart. */
export interface LexemeMemory {
  lexeme: Lexeme;
  curve: Array<{ t: string; r: number }>;
  reviews: Array<{ at: string; rating: number }>;
  due: string;
  retrievability: number;
  /** Desired retention (the 90% line). */
  target: number;
}
