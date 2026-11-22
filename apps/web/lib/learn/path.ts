/** Pure helpers for /learn (M3-04 path, M3-05 streak copy). */
import type { CoursePath, Enrolment, PathLesson, PathStats, PathUnit } from "./types";

/** Zig-zag offsets in px (Learn — home & path artboard); repeats every 8 lessons. */
export const ZIGZAG = [0, -70, -100, -70, 0, 70, 100, 70] as const;

export interface PathNodeView {
  lesson: PathLesson;
  unit: PathUnit;
  /** 1-based position in its unit ("Lesson 3"). */
  number: number;
  /** The lesson before this one in the whole course (unlock rule: finish the previous lesson). */
  previous: PathLesson | null;
  offset: number;
}

/** Every lesson in course order, with what each node needs to render. */
export function flattenPath(path: CoursePath): PathNodeView[] {
  const out: PathNodeView[] = [];
  let previous: PathLesson | null = null;
  let i = 0;
  for (const unit of path.units) {
    unit.lessons.forEach((lesson, index) => {
      out.push({ lesson, unit, number: index + 1, previous, offset: ZIGZAG[i % ZIGZAG.length]! });
      previous = lesson;
      i++;
    });
  }
  return out;
}

export const currentLesson = (path: CoursePath): PathLesson | null =>
  path.units.flatMap((u) => u.lessons).find((l) => l.state === "current") ?? null;

/** Why a node is locked, in the learner's words. */
export function lockedReason(previous: PathLesson | null): string {
  return previous ? `Finish “${previous.title}” to unlock this lesson.` : "Finish the lessons before this one to unlock it.";
}

export const minutes = (n: number): string => `${n} ${n === 1 ? "minute" : "minutes"}`;

/**
 * The daily-goal line under the streak (M3-05). Warm and never shaming (docs/08 → Copy voice):
 * a lost streak is "pick up where you left off", not a loss.
 */
export function streakMessage(stats: PathStats): { tone: "success" | "info"; title: string; text: string } {
  const goal = minutes(stats.daily_min);
  if (stats.goal_met_today) {
    return {
      tone: "success",
      title: "Goal met today",
      text: stats.streak_days > 1 ? `That's ${stats.streak_days} days in a row. See you tomorrow.` : "Nice work. See you tomorrow.",
    };
  }
  if (stats.streak_days > 0) {
    return {
      tone: "info",
      title: `${stats.streak_days}-day streak`,
      text: `Practise ${goal} today to keep it going.`,
    };
  }
  if (stats.xp_week > 0) {
    return { tone: "info", title: "Welcome back", text: `Pick up where you left off. ${goal} today starts a new streak.` };
  }
  return { tone: "info", title: `Daily goal: ${goal}`, text: "Finish a lesson or two to start your streak." };
}

/** The language /learn shows: the requested one if enrolled, else the most recent enrolment. */
export function pickLanguage(enrolments: Enrolment[], requested?: string | null): string | null {
  if (requested && enrolments.some((e) => e.lang === requested)) return requested;
  const latest = [...enrolments].sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  return latest?.lang ?? null;
}
