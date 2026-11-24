/**
 * The admin console's Usage and Errors pages (M7-03; docs/05-API.md → Admin): types for
 * `GET /v1/admin/usage` and `GET /v1/admin/errors`, and display helpers. Server Components read
 * them with lib/api-server.ts.
 */

export interface UsageTotals {
  lessons_started: number;
  lessons_completed: number;
  completion_rate: number | null;
  answers: number;
  correct: number;
  accuracy: number | null;
  review_sessions: number;
  cards_reviewed: number;
  reports: number;
  reports_per_100_lessons: number | null;
  learners: number;
}

export interface DayUsage {
  day: string;
  started: number;
  completed: number;
  completion_rate: number | null;
}

export interface LanguageUsage {
  lang: string;
  name: string;
  lessons_started: number;
  lessons_completed: number;
  completion_rate: number | null;
  answers: number;
  accuracy: number | null;
  review_sessions: number;
  cards_reviewed: number;
  reports: number;
  reports_per_100_lessons: number | null;
}

export interface LessonUsage {
  lesson_id: string;
  title: string | null;
  lang: string | null;
  started: number;
  completed: number;
  completion_rate: number | null;
}

export interface ItemTypeUsage {
  item_type: string | null;
  context: "lesson" | "review" | null;
  answers: number;
  correct: number;
  accuracy: number | null;
}

export interface RouteMetrics {
  method: string;
  route: string;
  requests: number;
  errors_4xx: number;
  errors_5xx: number;
  p50_ms: number | null;
  p95_ms: number | null;
  samples: number;
}

export interface Usage {
  window_days: number;
  since: string;
  until: string;
  analytics_enabled: boolean;
  key_rotation_days: number;
  totals: UsageTotals;
  by_day: DayUsage[];
  by_language: LanguageUsage[];
  by_lesson: LessonUsage[];
  by_item_type: ItemTypeUsage[];
  requests: { since: string; sample_size: number; routes: RouteMetrics[] };
}

export interface ErrorGroup {
  fingerprint: string;
  source: "api" | "web";
  kind: string;
  message: string;
  route: string | null;
  status: number | null;
  count: number;
  first_seen: string;
  last_seen: string;
  releases: string[];
  last_request_id: string | null;
}

export interface ErrorsPage {
  window_days: number;
  source: "" | "api" | "web";
  events: number;
  groups: ErrorGroup[];
  limit: number;
  reporter: string;
  retention_days: number;
}

/** The periods the pages offer (the API takes any 1–90 / 1–30). */
export const PERIODS = [7, 30] as const;

/** `?days=` as one of PERIODS (7 by default). */
export function periodOf(value: string): (typeof PERIODS)[number] {
  return value === "30" ? 30 : 7;
}

/** "62%" (a share 0–1; may pass 100% per day), or "—" when there is nothing to divide by. */
export function percent(share: number | null): string {
  return share === null ? "—" : `${Math.round(share * 100)}%`;
}

/** A bar's width for a share (0–100, capped). */
export function barWidth(share: number | null): string {
  return `${Math.max(0, Math.min(100, Math.round((share ?? 0) * 100)))}%`;
}

/** "182 ms" / "—". */
export function ms(value: number | null): string {
  return value === null ? "—" : `${value < 10 ? value.toFixed(1) : Math.round(value)} ms`;
}

export const EXERCISE_LABEL: Record<string, string> = {
  choose_meaning: "Choose the meaning",
  choose_target: "Choose the word",
  listen_type: "Listen and type",
  match_pairs: "Match pairs",
  speak_compare: "Speak",
};

/** An exercise type in words ("Listen and type"), the code itself when unknown. */
export const exerciseLabel = (type: string | null): string => (type ? (EXERCISE_LABEL[type] ?? type) : "Unknown");

export const SOURCE_LABEL: Record<ErrorGroup["source"], string> = { api: "API", web: "Browser" };
