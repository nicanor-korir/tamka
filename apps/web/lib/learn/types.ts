/** Wire types for the learner journey (docs/05-API.md → Session and auth, Courses and lessons). */

/** Why the learner is learning a language (the enrolment's `goal`; M8-03b). It only personalises copy. */
export type Goal = "family" | "travel" | "work" | "school" | "culture" | "other";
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
  /** M8-05: the account's sign-in phone number, masked (`+254 7•• ••• 678`). */
  phone_masked?: string;
  roles: string[];
  timezone: string;
  /** What the learner changed in /settings (M8-03); GET /v1/me/settings fills in the defaults. */
  settings: Record<string, unknown>;
  enrolments: Enrolment[];
  /** When the account (or guest) was created: "Learning since" (M8-03). */
  created_at?: string;
  /** Reviewers only (M8-03): the languages they review, and where they're a lead. */
  /** `area` (A4, C-01): the dialect or area they gave when they signed up to review. */
  reviewer_languages?: Array<{ lang: string; is_lead: boolean; area?: string | null }>;
  /** Accounts only (M8-03): what "Delete account" does. */
  deletion_policy?: DeletionPolicy;
}

/** Deactivated now and final after `grace_days`; then `retain` keeps everything, `anonymise` removes the email and recordings. */
export interface DeletionPolicy {
  grace_days: number;
  final_action: "retain" | "anonymise";
}

export type LessonState = "done" | "current" | "locked";

/** A verified word or phrase from served content, with its clip when there is one (design pass). */
export interface KeyPhrase {
  /** Lexeme id. */
  id: string;
  text: string;
  gloss_en: string;
  /** Verified, unless SERVE_PENDING_CONTENT (dev). */
  trust: "verified" | "pending_review" | "ai_generated";
  audio_url?: string | null;
  audio_source?: "native" | "synthetic" | null;
}

export interface PathLesson {
  id: string;
  title: string;
  state: LessonState;
  est_minutes: number;
  /** The lesson's first target phrase; null when it has none (older API: missing). */
  key_phrase?: KeyPhrase | null;
}

export interface PathUnit {
  id: string;
  title: string;
  subtitle: string | null;
  /** GET /v1/units/{id}/guidebook has something to show (the unit has `guidebook_md`). */
  has_guidebook: boolean;
  /** Distinct verified words the unit teaches (older API: missing). */
  word_count?: number;
  lessons: PathLesson[];
}

/** GET /v1/courses/{lang}/phrase-of-the-day. */
export interface PhraseOfTheDay {
  /** The learner's local date, YYYY-MM-DD. */
  date: string;
  lang: string;
  phrase: KeyPhrase;
  /** The first lesson that teaches it. */
  lesson_id: string;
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
