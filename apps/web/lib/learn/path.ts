/** Pure helpers for /learn (M3-04 path, M3-05 streak copy). */
import type { CoursePath, Enrolment, KeyPhrase, PathLesson, PathStats, PathUnit } from "./types";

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

/**
 * Which units /learn shows: every unit the learner has started (a lesson done or current), then
 * the next unit as a locked preview (its banner and its locked nodes, so the page is never empty;
 * design pass), then nothing. With every lesson done, every unit shows and there's no preview.
 */
export function visibleUnits(path: CoursePath): { units: PathUnit[]; preview: { unit: PathUnit; previous: PathUnit | null } | null } {
  const firstLocked = path.units.findIndex((u) => u.lessons.every((l) => l.state === "locked"));
  if (firstLocked === -1) return { units: path.units, preview: null };
  return {
    units: path.units.slice(0, firstLocked),
    preview: { unit: path.units[firstLocked]!, previous: path.units[firstLocked - 1] ?? null },
  };
}

/** Why a unit is locked, in the learner's words. */
export function lockedUnitReason(previous: PathUnit | null, lessons: number): string {
  const count = `${lessons} ${lessons === 1 ? "lesson" : "lessons"}`;
  return previous ? `Finish “${previous.title}” to unlock its ${count}.` : `Finish the units before this one to unlock its ${count}.`;
}

export const guidebookHref = (unitId: string): string => `/learn/unit/${encodeURIComponent(unitId)}/guide`;

export const currentLesson =(path: CoursePath): PathLesson | null =>
  path.units.flatMap((u) => u.lessons).find((l) => l.state === "current") ?? null;

/** Why a node is locked, in the learner's words. */
export function lockedReason(previous: PathLesson | null): string {
  return previous ? `Finish “${previous.title}” to unlock this lesson.` : "Finish the lessons before this one to unlock it.";
}

export const minutes = (n: number): string => `${n} ${n === 1 ? "minute" : "minutes"}`;

/**
 * The streak card (M3-05). A day counts with one completed lesson or review (owner decision
 * 2026-11-23); minutes are the separate ring (dailyGoal). Warm and never shaming (docs/08 → Copy
 * voice): a lost streak is "pick up where you left off", not a loss.
 */
export function streakMessage(stats: PathStats): { tone: "success" | "info"; title: string; text: string } {
  if (stats.practised_today) {
    return {
      tone: "success",
      title: "Practised today",
      text: stats.streak_days > 1 ? `That's ${stats.streak_days} days in a row. See you tomorrow.` : "Nice work. See you tomorrow.",
    };
  }
  if (stats.streak_days > 0) {
    return { tone: "info", title: `${stats.streak_days}-day streak`, text: "Finish a lesson or a review today to keep it going." };
  }
  if (stats.xp_week > 0) {
    return { tone: "info", title: "Welcome back", text: "Pick up where you left off. One lesson today starts a new streak." };
  }
  return { tone: "info", title: "Start your streak", text: "Finish a lesson today. Every day with a lesson or a review counts." };
}

export interface DailyGoal {
  /** 0–daily_min, for the ring. */
  value: number;
  max: number;
  /** The ring's text equivalent: "6 of 10 minutes today". */
  label: string;
  title: string;
  text: string;
  met: boolean;
}

/** The daily-minutes ring on /learn (lesson + review minutes today vs `daily_min`). */
export function dailyGoal(stats: PathStats): DailyGoal {
  const max = Math.max(1, stats.daily_min);
  const value = Math.min(Math.max(0, stats.minutes_today), max);
  const left = max - value;
  return {
    value,
    max,
    label: `${stats.minutes_today} of ${minutes(stats.daily_min)} today`,
    title: `Daily goal: ${minutes(stats.daily_min)}`,
    text: stats.goal_met_today ? "Ring closed. Anything more is a bonus." : stats.minutes_today > 0 ? `${minutes(left)} to close the ring.` : "Lessons and reviews both fill the ring.",
    met: stats.goal_met_today,
  };
}

/**
 * The language /learn shows: the requested one if enrolled, else the learner's main course (set in
 * /settings, M8-03: `me.settings.main_lang`) if still enrolled, else the most recent enrolment.
 */
export function pickLanguage(enrolments: Enrolment[], requested?: string | null, main?: unknown): string | null {
  if (requested && enrolments.some((e) => e.lang === requested)) return requested;
  if (typeof main === "string" && enrolments.some((e) => e.lang === main)) return main;
  const latest = [...enrolments].sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  return latest?.lang ?? null;
}

/** Nobody has finished a lesson in this course yet: /learn shows "Start here" (design pass item 5). */
export const isNewLearner = (path: CoursePath): boolean => !path.units.some((u) => u.lessons.some((l) => l.state === "done"));

/** "Start here": lesson 1 of the course and its first phrase (from the path's key phrases). */
export function startHere(path: CoursePath): { lesson: PathLesson; phrase: KeyPhrase | null } | null {
  const lesson = path.units[0]?.lessons[0];
  return lesson ? { lesson, phrase: lesson.key_phrase ?? null } : null;
}

/** A unit's progress and size for its banner: "0 of 2 lessons · 11 words" (design pass item 7). */
export function unitProgress(unit: PathUnit): { done: number; total: number; text: string } {
  const done = unit.lessons.filter((l) => l.state === "done").length;
  const total = unit.lessons.length;
  const lessons = `${done} of ${total} ${total === 1 ? "lesson" : "lessons"}`;
  const words = unit.word_count ? ` · ${unit.word_count} ${unit.word_count === 1 ? "word" : "words"}` : "";
  return { done, total, text: `${lessons}${words}` };
}
