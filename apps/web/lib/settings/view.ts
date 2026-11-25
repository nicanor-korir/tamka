/** Display helpers for /settings (M8-03). */
import type { CoursePath, Goal } from "@/lib/learn/types";

export interface CourseRow {
  lang: string;
  name: string;
  /** "Unit 2 · Market" (where the current lesson is), "Course finished", "Lessons on their way"; null if the path didn't load. */
  summary: string | null;
  /** The course's own daily goal in minutes (M8-03b). */
  dailyMin: number;
  /** Why the learner is learning it (M8-03b); null if never chosen. */
  goal: Goal | null;
}

/** Where the learner is in a course, from its path. */
export function courseSummary(path: CoursePath): string {
  if (path.units.length === 0) return "Lessons on their way";
  const index = path.units.findIndex((u) => u.lessons.some((l) => l.state === "current"));
  if (index < 0) return "Course finished";
  return `Unit ${index + 1} · ${path.units[index]!.title}`;
}

/** "November 2026" (English month, as the rest of the app). */
export function learningSince(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
}
