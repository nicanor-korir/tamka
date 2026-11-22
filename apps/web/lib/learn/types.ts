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
  lessons: PathLesson[];
}

export interface PathStats {
  streak_days: number;
  xp_week: number;
  reviews_due: number;
  goal_met_today: boolean;
  daily_min: number;
}

export interface CoursePath {
  units: PathUnit[];
  stats: PathStats;
}
