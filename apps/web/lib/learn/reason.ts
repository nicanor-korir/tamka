/**
 * Why the learner is learning a language (M8-03b, "Personal goals"): chosen in onboarding for each
 * course and changed in /settings (the enrolment's `goal`). For now it only personalises a line of
 * copy (the daily-goal card on /learn); it never changes what is taught or in what order.
 */
import type { Goal } from "@/lib/learn/types";

export const REASONS: Array<{ id: Goal; title: string; note: string }> = [
  { id: "family", title: "Family & heritage", note: "Talk with parents and grandparents" },
  { id: "travel", title: "Travel", note: "Get around, bargain, make friends" },
  { id: "work", title: "Work", note: "Colleagues, clients, meetings" },
  { id: "school", title: "School or exams", note: "Classes, homework and exams" },
  { id: "culture", title: "Music & culture", note: "Understand songs, shows and jokes" },
  { id: "other", title: "Something else", note: "Friends, curiosity, anything" },
];

const FOR: Record<Goal, string | null> = {
  family: "for family and heritage",
  travel: "for travel",
  work: "for work",
  school: "for school or exams",
  culture: "for music and culture",
  other: null,
};

export const isGoal = (value: unknown): value is Goal => REASONS.some((r) => r.id === value);

/** "You're learning Kiswahili for travel." — null when there's nothing to say (no reason, or "Something else"). */
export function reasonLine(goal: Goal | null | undefined, languageName: string): string | null {
  const why = goal ? FOR[goal] : null;
  return why ? `You're learning ${languageName} ${why}.` : null;
}
