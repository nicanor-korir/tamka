/** Wire types for the learner journey (docs/05-API.md → Session and auth, Courses and lessons). */

export type Goal = "family" | "travel" | "work" | "culture";
export type Level = "new" | "some";
export type DailyMinutes = 5 | 10 | 15 | 20;

export interface EnrolmentIn {
  lang: string;
  goal: Goal;
  daily_min: DailyMinutes;
  level: Level;
  timezone?: string;
}

export interface Enrolment {
  lang: string;
  goal: Goal | null;
  daily_min: number;
  level: Level;
  created_at: string;
}

export interface Me {
  kind: "guest" | "user";
  id: string;
  email?: string;
  roles: string[];
  timezone: string;
  settings: Record<string, unknown>;
  enrolments: Enrolment[];
}

export type LessonState = "done" | "current" | "locked";

export interface PathLesson {
  id: string;
  title: string;
  state: LessonState;
  est_minutes: number;
}

export interface PathUnit {
  id: string;
  title: string;
  subtitle: string | null;
  /** GET /v1/units/{id}/guidebook has something to show (the unit has `guidebook_md`). */
  has_guidebook: boolean;
  lessons: PathLesson[];
}

/** GET /v1/units/{id}/guidebook (docs/05-API.md → Courses and lessons). */
export interface Guidebook {
  unit: { id: string; lang: string; position: number; title: string; subtitle: string | null };
  /** The unit's `guidebook_md` from content/, rendered by lib/guidebook/markdown.tsx. */
  markdown: string;
  phrases: Array<{ id: string; text: string; gloss_en: string; trust: "verified" | "pending_review" | "ai_generated" }>;
}

export interface PathStats {
  /** Consecutive local days with a completed lesson or review session (owner decision 2026-11-23). */
  streak_days: number;
  xp_week: number;
  reviews_due: number;
  /** Today already counts for the streak (a lesson or review session was completed). */
  practised_today: boolean;
  /** Whole lesson + review minutes today: the daily-goal ring, separate from the streak. */
  minutes_today: number;
  /** minutes_today >= daily_min. */
  goal_met_today: boolean;
  daily_min: number;
}

export interface CoursePath {
  units: PathUnit[];
  stats: PathStats;
}
