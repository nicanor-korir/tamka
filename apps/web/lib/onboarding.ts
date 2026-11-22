/** Onboarding (M3-02): step logic, the enrolment payload and the hand-off to the first lesson. */
import { getJson, postJson } from "@/lib/api/client";
import { currentLesson } from "@/lib/learn/path";
import type { CoursePath, DailyMinutes, EnrolmentIn, Goal, Level } from "@/lib/learn/types";

export type Step = 1 | 2 | 3;

export interface OnboardingState {
  step: Step;
  lang: string | null;
  goal: Goal | null;
  dailyMin: DailyMinutes;
  level: Level | null;
}

export const GOALS: Array<{ id: Goal; title: string; note: string }> = [
  { id: "family", title: "Family & heritage", note: "Talk with parents and grandparents" },
  { id: "travel", title: "Travel", note: "Get around, bargain, make friends" },
  { id: "work", title: "Work", note: "Colleagues, clients, meetings" },
  { id: "culture", title: "Music & culture", note: "Understand songs, shows and jokes" },
];

export const MINUTES: DailyMinutes[] = [5, 10, 15, 20];

export const LEVELS: Array<{ id: Level; title: string; note: string }> = [
  { id: "new", title: "I’m new", note: "Start from the first greeting." },
  { id: "some", title: "I know some", note: "You’ll still start with greetings. They’ll go quickly." },
];

/**
 * Minutes default to 10 and level to "I'm new" (as in the Onboarding artboard), so the quickest
 * route is: language, Continue, goal, Continue, Start. Language and goal have no default.
 */
export function initialState(lang: string | null = null): OnboardingState {
  return { step: 1, lang, goal: null, dailyMin: 10, level: "new" };
}

export type Action =
  | { type: "lang"; lang: string }
  | { type: "goal"; goal: Goal }
  | { type: "minutes"; dailyMin: DailyMinutes }
  | { type: "level"; level: Level }
  | { type: "next" }
  | { type: "back" };

/** A choice is required before Continue (or Start, on the last step). */
export function canContinue(state: OnboardingState): boolean {
  if (state.step === 1) return state.lang !== null;
  if (state.step === 2) return state.goal !== null;
  return state.lang !== null && state.goal !== null && state.level !== null;
}

export function reducer(state: OnboardingState, action: Action): OnboardingState {
  switch (action.type) {
    case "lang":
      return { ...state, lang: action.lang };
    case "goal":
      return { ...state, goal: action.goal };
    case "minutes":
      return { ...state, dailyMin: action.dailyMin };
    case "level":
      return { ...state, level: action.level };
    case "next":
      return state.step < 3 && canContinue(state) ? { ...state, step: (state.step + 1) as Step } : state;
    case "back":
      return state.step > 1 ? { ...state, step: (state.step - 1) as Step } : state;
  }
}

/** The browser's IANA time zone, for streak days (docs/05 → POST /enrolments). */
export function browserTimeZone(): string | undefined {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || undefined;
  } catch {
    return undefined;
  }
}

export function enrolmentPayload(state: OnboardingState, timezone: string | undefined): EnrolmentIn {
  if (!state.lang || !state.goal || !state.level) throw new Error("Onboarding isn't complete");
  const payload: EnrolmentIn = { lang: state.lang, goal: state.goal, daily_min: state.dailyMin, level: state.level };
  if (timezone) payload.timezone = timezone;
  return payload;
}

/**
 * Enrols the learner (starting a guest session if there is none) and returns where to go next:
 * the path's `current` lesson, or /learn if every lesson is already done.
 */
export async function startCourse(state: OnboardingState, timezone?: string): Promise<string> {
  const payload = enrolmentPayload(state, timezone ?? browserTimeZone());
  await postJson("/enrolments", payload);
  const path = await getJson<CoursePath>(`/courses/${encodeURIComponent(payload.lang)}/path`);
  const lesson = currentLesson(path);
  return lesson ? `/lesson/${encodeURIComponent(lesson.id)}` : "/learn";
}
