/** Browser-side review calls (docs/05-API.md → Reviews (FSRS)). Transport: lib/api/client.ts. */
import { getJson, postJson } from "@/lib/api/client";
import type { LexemeMemory, ReviewCompleteResult, ReviewMode } from "./types";

export const parseMode = (raw: unknown): ReviewMode => (raw === "listening" ? "listening" : "mixed");

/** The server bounds the session with its own clock (review_session_id); duration_ms is display only. */
export const completeReview = (body: { duration_ms: number; review_session_id: string }): Promise<ReviewCompleteResult> =>
  postJson<ReviewCompleteResult>("/reviews/complete", body);

export const getMemory = (lexemeId: string): Promise<LexemeMemory> => getJson<LexemeMemory>(`/lexemes/${encodeURIComponent(lexemeId)}/memory`);

export const reviewHref = (lang: string): string => `/review?lang=${encodeURIComponent(lang)}`;

export const sessionHref = (lang: string, mode: ReviewMode): string =>
  `/review/session?lang=${encodeURIComponent(lang)}&mode=${mode}`;
