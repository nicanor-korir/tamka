/**
 * Pure helpers for /progress (M8-02): the calendar grid, week bars, skill names and the weakest-
 * skill tip, unit notes, the words table (sort, next review) and the highlight tiles. The numbers
 * are the API's (GET /v1/me/progress); this file only decides how they read.
 */
import { reviewHref } from "@/lib/review/api";
import type { WordMemory } from "@/lib/review/types";
import type { CalendarDay, Progress, Skill, SkillId, UnitProgress, WeekDay } from "./types";

export const progressHref = (lang: string, extra: Record<string, string> = {}): string => {
  const q = new URLSearchParams({ lang, ...extra });
  return `/progress?${q.toString()}`;
};

const plural = (n: number, one: string, many = `${one}s`): string => `${n} ${n === 1 ? one : many}`;

/** A YYYY-MM-DD local date as a UTC midnight Date (formatting it in UTC never shifts the day). */
const dateOf = (iso: string): Date => new Date(`${iso}T00:00:00Z`);
const fmt = (iso: string, options: Intl.DateTimeFormatOptions): string => new Intl.DateTimeFormat("en-GB", { ...options, timeZone: "UTC" }).format(dateOf(iso));

/** "November" (the calendar's title). */
export const monthName = (today: string): string => fmt(today, { month: "long" });

// ───────────── calendar ─────────────

export type DayState = "none" | "practised" | "goal" | "future";

export const dayState = (day: CalendarDay, today: string): DayState =>
  day.date > today ? "future" : day.goal_met ? "goal" : day.practised ? "practised" : "none";

/** The month as Monday-first weeks; `null` pads the days before the 1st and after the last. */
export function calendarWeeks(days: CalendarDay[]): Array<Array<CalendarDay | null>> {
  if (days.length === 0) return [];
  const lead = (dateOf(days[0]!.date).getUTCDay() + 6) % 7; // Monday = 0
  const cells: Array<CalendarDay | null> = [...Array<null>(lead).fill(null), ...days];
  while (cells.length % 7 !== 0) cells.push(null);
  const weeks: Array<Array<CalendarDay | null>> = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}

/** The cell's text alternative: "Tuesday 3 November, today: goal met, 12 minutes". */
export function dayLabel(day: CalendarDay, today: string): string {
  const name = `${fmt(day.date, { weekday: "long", day: "numeric", month: "long" })}${day.date === today ? ", today" : ""}`;
  const state = dayState(day, today);
  if (state === "future") return `${name}: still to come`;
  if (state === "none") return `${name}: no practice`;
  return `${name}: ${state === "goal" ? "goal met" : "practised"}, ${plural(day.minutes, "minute")}`;
}

export const WEEKDAYS = [
  { short: "M", long: "Monday" },
  { short: "T", long: "Tuesday" },
  { short: "W", long: "Wednesday" },
  { short: "T", long: "Thursday" },
  { short: "F", long: "Friday" },
  { short: "S", long: "Saturday" },
  { short: "S", long: "Sunday" },
] as const;

// ───────────── week bars ─────────────

export interface WeekBar {
  short: string;
  long: string;
  xp: number;
  /** 0–100, of the week's best day; a day with any XP shows at least a sliver. */
  height: number;
  today: boolean;
  future: boolean;
}

export function weekBars(week: WeekDay[], today: string): WeekBar[] {
  const max = Math.max(0, ...week.map((d) => d.xp));
  return week.map((d, i) => ({
    short: d.date === today ? "Today" : WEEKDAYS[i]?.short ?? "",
    long: WEEKDAYS[i]?.long ?? fmt(d.date, { weekday: "long" }),
    xp: d.xp,
    height: max > 0 && d.xp > 0 ? Math.max(6, Math.round((d.xp / max) * 100)) : 0,
    today: d.date === today,
    future: d.date > today,
  }));
}

// ───────────── skills ─────────────

export const SKILL_COPY: Record<SkillId, { name: string; what: string }> = {
  reading: { name: "Reading", what: "Read a phrase, pick its meaning" },
  recall: { name: "Recall", what: "See the meaning, pick the phrase" },
  listening: { name: "Listening", what: "Hear it, type what you heard" },
  spelling: { name: "Spelling", what: "Typed exactly, accents and tildes included" },
  matching: { name: "Matching", what: "Pairs matched with no wrong tap" },
};

export const percent = (score: number): string => `${Math.round(Math.min(Math.max(score, 0), 1) * 100)}%`;

export interface PracticeAction {
  href: string;
  label: string;
}

/**
 * Where practice happens next, always a page that exists: the review hub when words are due
 * (it has a Listening mode), else the next lesson, else the path.
 */
export function practiceAction(p: Pick<Progress, "lang" | "reviews_due" | "current_lesson">, skill?: SkillId | null): PracticeAction {
  if (p.reviews_due > 0) {
    const listening = skill === "listening" || skill === "spelling";
    return { href: listening ? `${reviewHref(p.lang)}&mode=listening` : reviewHref(p.lang), label: listening ? "Practise listening" : "Review now" };
  }
  if (p.current_lesson) return { href: `/lesson/${encodeURIComponent(p.current_lesson.id)}`, label: `Next lesson: ${p.current_lesson.title}` };
  return { href: `/learn?lang=${encodeURIComponent(p.lang)}`, label: "Back to your path" };
}

const TIP: Record<SkillId, string> = {
  reading: "Reading is your weakest skill: picking the meaning of a phrase you read.",
  recall: "Recall is your weakest skill: finding the phrase for a meaning.",
  listening: "Listening is your weakest skill: typing what you hear.",
  spelling: "Spelling is your weakest skill: answers you heard right but typed with a missing accent or tilde, or a small typo.",
  matching: "Matching is your weakest skill: pairs take a wrong tap or two.",
};

/** The weakest-skill tip (the API picks it once two skills have enough answers), or null. */
export function skillTip(p: Pick<Progress, "lang" | "reviews_due" | "current_lesson" | "weakest_skill" | "skills">): { text: string; action: PracticeAction } | null {
  const id = p.weakest_skill;
  if (!id) return null;
  const skill = p.skills.find((s) => s.id === id);
  if (!skill || skill.score === null) return null;
  return { text: TIP[id], action: practiceAction(p, id) };
}

/** Answers a skill needs before it's scored (the API's MIN_ANSWERS, tamka.progress.summary). */
export const SKILL_MIN_ANSWERS = 5;

/** "72%" and "of 14 answers", or "Not yet" and "2 of 5 answers" (short: the bars stay aligned). */
export function skillValue(skill: Skill): { value: string; detail: string } {
  if (skill.score === null) return { value: "Not yet", detail: skill.answers > 0 ? `${skill.answers} of ${SKILL_MIN_ANSWERS} answers` : "No answers yet" };
  return { value: percent(skill.score), detail: `of ${plural(skill.answers, "answer")}` };
}

// ───────────── units ─────────────

export function unitNote(unit: UnitProgress, index: number): string {
  if (unit.state === "done") return "Complete · review keeps it fresh";
  if (unit.state === "current" || unit.lessons_done > 0) return `${unit.lessons_done} of ${plural(unit.lessons_total, "lesson")}`;
  return index > 0 ? `Unlocks after Unit ${index}` : "Locked";
}

// ───────────── words ─────────────

export type WordSort = "strength" | "due" | "word";
export const parseSort = (raw: unknown): WordSort => (raw === "due" || raw === "word" ? raw : "strength");

/** Rows per page before "Show all". */
export const WORDS_PAGE = 20;

const collator = new Intl.Collator("en", { sensitivity: "base", numeric: true });

/** strength: weakest first (the API's order) · due: soonest first · word: A to Z. Ties by id. */
export function sortWords(words: WordMemory[], sort: WordSort): WordMemory[] {
  const byId = (a: WordMemory, b: WordMemory) => a.lexeme.id.localeCompare(b.lexeme.id);
  const out = [...words];
  if (sort === "strength") out.sort((a, b) => a.retrievability - b.retrievability || byId(a, b));
  else if (sort === "due") out.sort((a, b) => Date.parse(a.due) - Date.parse(b.due) || byId(a, b));
  else out.sort((a, b) => collator.compare(a.lexeme.text, b.lexeme.text) || byId(a, b));
  return out;
}

/** The learner's local date (YYYY-MM-DD) of an instant. */
export function localDate(iso: string, timeZone: string): string {
  try {
    return new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(iso));
  } catch {
    return new Date(iso).toISOString().slice(0, 10);
  }
}

const daysBetween = (from: string, to: string): number => Math.round((dateOf(to).getTime() - dateOf(from).getTime()) / 86_400_000);

/** "Due now", "Today", "Tomorrow", "In 3 days" (up to two weeks), else "3 Dec". */
export function nextReview(due: string, now: string, today: string, timeZone: string): string {
  if (Date.parse(due) <= Date.parse(now)) return "Due now";
  const day = localDate(due, timeZone);
  const n = daysBetween(today, day);
  if (n <= 0) return "Today";
  if (n === 1) return "Tomorrow";
  if (n <= 14) return `In ${n} days`;
  return fmt(day, { day: "numeric", month: "short" });
}

// ───────────── highlight tiles ─────────────

export interface Tile {
  id: "streak" | "words" | "minutes" | "accuracy";
  label: string;
  value: string;
  detail: string;
  /** The detail is good news (leaf, bold): "+12 this month". */
  positive?: boolean;
}

export function tiles(p: Progress, languageName: string): Tile[] {
  const h = p.highlights;
  return [
    {
      id: "streak",
      label: "Streak",
      value: plural(h.streak_days, "day"),
      detail: h.longest_streak_days > 0 ? `Longest: ${plural(h.longest_streak_days, "day")}` : "One lesson or review a day keeps it going",
    },
    {
      id: "words",
      label: "Words learned",
      value: String(h.words_learned),
      detail: h.words_new_this_month > 0 ? `+${h.words_new_this_month} this month` : h.words_learned > 0 ? `${h.words_strong} strong right now` : `None yet in ${languageName}`,
      positive: h.words_new_this_month > 0,
    },
    {
      id: "minutes",
      label: "Minutes this month",
      value: String(h.minutes_this_month),
      detail: `Goal ${h.daily_goal_min} min/day · met ${plural(h.goal_days_this_month, "day")}`,
    },
    {
      id: "accuracy",
      label: "Answers right",
      value: h.answers > 0 ? percent(h.accepted / h.answers) : "None yet",
      detail: h.answers > 0 ? `of ${plural(h.answers, "answer")} in ${languageName}` : "Your first lesson fills this in",
    },
  ];
}

/** Nothing practised and no words yet: the page leads with "Start your first lesson". */
export const isBrandNew = (p: Progress): boolean => p.highlights.longest_streak_days === 0 && p.highlights.words_learned === 0 && p.highlights.answers === 0;
