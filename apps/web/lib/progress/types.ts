/** Wire types for the progress page (docs/05-API.md → Progress: GET /v1/me/progress?lang=). */
import type { WordMemory } from "@/lib/review/types";

/** Skills by exercise type (tamka.progress.summary.skills). */
export type SkillId = "reading" | "recall" | "listening" | "spelling" | "matching";

export interface ProgressHighlights {
  /** As on /learn: consecutive local days with a completed lesson or review, all languages. */
  streak_days: number;
  longest_streak_days: number;
  practised_today: boolean;
  /** Words in this language with an FSRS card (servable words only). */
  words_learned: number;
  /** Of those, first reviewed this local month. */
  words_new_this_month: number;
  /** Retrievability ≥ 0.85 now. */
  words_strong: number;
  /** Lesson and review minutes this local month, all languages. */
  minutes_this_month: number;
  goal_days_this_month: number;
  daily_goal_min: number;
  /** Lesson XP this local week (Monday start), all languages. */
  xp_week: number;
  /** Graded answers in this language (lessons and reviews), and how many were accepted. */
  answers: number;
  accepted: number;
}

export interface CalendarDay {
  /** YYYY-MM-DD, the learner's local day. */
  date: string;
  minutes: number;
  /** At least one completed lesson or review session: a streak day. */
  practised: boolean;
  /** The day's minutes reached the daily goal. */
  goal_met: boolean;
}

export interface WeekDay {
  date: string;
  xp: number;
  minutes: number;
}

export interface Skill {
  id: SkillId;
  /** The answers the score is out of. */
  answers: number;
  /** 0–1; null below 5 answers ("not enough answers yet"). */
  score: number | null;
}

export type UnitState = "done" | "current" | "locked";

export interface UnitProgress {
  id: string;
  title: string;
  lessons_total: number;
  lessons_done: number;
  state: UnitState;
}

export interface LessonRef {
  id: string;
  title: string;
  unit_id: string;
  est_minutes: number;
}

/** GET /v1/me/progress?lang= */
export interface Progress {
  lang: string;
  /** The IANA zone the days are counted in (the learner's, else Africa/Nairobi). */
  timezone: string;
  /** The learner's local date, YYYY-MM-DD. */
  today: string;
  /** Server time of the response (ISO). */
  now: string;
  highlights: ProgressHighlights;
  /** Every day of the current local month. */
  calendar: CalendarDay[];
  /** Monday to Sunday of the current local week. */
  week: WeekDay[];
  skills: Skill[];
  weakest_skill: SkillId | null;
  units: UnitProgress[];
  /** The first lesson not done; null when every lesson is done (or there's no content). */
  current_lesson: LessonRef | null;
  reviews_due: number;
  /** Weakest first, at most 500. */
  words: WordMemory[];
  words_total: number;
}
