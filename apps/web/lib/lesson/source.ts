/**
 * Where a player run comes from (M4-02: one player, no fork). A lesson (GET /lessons/{id}) or a
 * review session (GET /reviews/session). Both feed the same reducer: a review run is shaped like a
 * lesson run, with its review_session_id in place of the lesson_session_id.
 */
import { reviewHref } from "@/lib/review/api";
import type { ReviewMode, ReviewSessionPayload } from "@/lib/review/types";
import type { LessonPayload } from "./types";

export type PlayerSource =
  | { kind: "lesson"; payload: LessonPayload }
  | { kind: "review"; lang: string; mode: ReviewMode; payload: ReviewSessionPayload };

/** The attempt `context` (docs/05 → Attempts): review answers update cards as reviews. */
export type AttemptContext = PlayerSource["kind"];

export const lessonSource = (payload: LessonPayload): PlayerSource => ({ kind: "lesson", payload });

/** The run as the reducer sees it. */
export function runPayload(source: PlayerSource): LessonPayload {
  if (source.kind === "lesson") return source.payload;
  return {
    lesson: { id: `review.${source.lang}`, unit_id: "", lang: source.lang, position: 0, title: "Review", est_minutes: 0 },
    items: source.payload.items,
    lesson_session_id: source.payload.review_session_id,
    prefs: source.payload.prefs,
  };
}

/** Where Quit and "nothing to practise" go. */
export const exitHref = (source: PlayerSource): string => (source.kind === "lesson" ? "/learn" : reviewHref(source.lang));
