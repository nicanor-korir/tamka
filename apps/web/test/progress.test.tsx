import { cleanup, render, screen, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, describe, expect, it } from "vitest";
import { ProgressView } from "@/app/progress/ProgressView";
import { appNav } from "@/lib/learn/nav";
import type { Enrolment } from "@/lib/learn/types";
import type { CalendarDay, Progress, Skill } from "@/lib/progress/types";
import {
  calendarWeeks,
  dayLabel,
  dayState,
  isBrandNew,
  localDate,
  monthName,
  nextReview,
  parseSort,
  practiceAction,
  progressHref,
  skillTip,
  skillValue,
  sortWords,
  tiles,
  unitNote,
  weekBars,
} from "@/lib/progress/view";
import type { WordMemory } from "@/lib/review/types";

afterEach(cleanup);

/** Shapes mirror docs/05 → Progress. Words come from content/lexicon/sw.jsonl (verified). */
const NOW = "2026-11-24T09:00:00Z";
const TODAY = "2026-11-24"; // a Tuesday; 1 November 2026 is a Sunday
const at = (days: number) => new Date(Date.parse(NOW) + days * 86_400_000).toISOString();

const word = (id: string, text: string, gloss_en: string, retrievability: number, strength: WordMemory["strength"], dueInDays: number, state: WordMemory["state"] = "review"): WordMemory => ({
  lexeme: { id, text, gloss_en },
  retrievability,
  strength,
  state,
  due: at(dueInDays),
});

const WORDS: WordMemory[] = [
  word("sw.kwaheri", "Kwaheri", "goodbye", 0.41, "weak", -1),
  word("sw.asante", "Asante", "thank you", 0.72, "fading", -0.1),
  word("sw.ndiyo", "Ndiyo", "yes", 0.95, "strong", 0.004, "learning"),
  word("sw.habari_yako", "Habari yako?", "How are you? (lit. your news?)", 0.97, "strong", 3),
  word("sw.karibu", "Karibu", "welcome; you're welcome", 0.99, "strong", 21),
];

const calendar = (practised: Record<number, number> = {}, goal = 10): CalendarDay[] =>
  Array.from({ length: 30 }, (_, i) => {
    const d = i + 1;
    const minutes = practised[d] ?? 0;
    return { date: `2026-11-${String(d).padStart(2, "0")}`, minutes, practised: d in practised, goal_met: minutes >= goal };
  });

const skill = (id: Skill["id"], answers: number, score: number | null): Skill => ({ id, answers, score });

const progress = (over: Partial<Progress> = {}): Progress => ({
  lang: "sw",
  timezone: "Africa/Nairobi",
  today: TODAY,
  now: NOW,
  highlights: {
    streak_days: 3,
    longest_streak_days: 5,
    practised_today: true,
    words_learned: 5,
    words_new_this_month: 4,
    words_strong: 3,
    minutes_this_month: 41,
    goal_days_this_month: 2,
    daily_goal_min: 10,
    xp_week: 58,
    answers: 40,
    accepted: 34,
  },
  calendar: calendar({ 3: 4, 4: 12, 22: 6, 23: 11, 24: 5 }),
  week: [
    { date: "2026-11-23", xp: 33, minutes: 11 },
    { date: "2026-11-24", xp: 25, minutes: 5 },
    ...["25", "26", "27", "28", "29"].map((d) => ({ date: `2026-11-${d}`, xp: 0, minutes: 0 })),
  ],
  skills: [skill("reading", 20, 0.9), skill("recall", 10, 0.8), skill("listening", 8, 0.75), skill("spelling", 6, 0.5), skill("matching", 2, null)],
  weakest_skill: "spelling",
  units: [
    { id: "sw.u01", title: "Greetings", lessons_total: 2, lessons_done: 2, state: "done" },
    { id: "sw.u02", title: "At the market", lessons_total: 2, lessons_done: 1, state: "current" },
    { id: "sw.u03", title: "Numbers", lessons_total: 3, lessons_done: 0, state: "locked" },
  ],
  current_lesson: { id: "sw.u02.l02", title: "How much is it?", unit_id: "sw.u02", est_minutes: 5 },
  reviews_due: 2,
  words: WORDS,
  words_total: WORDS.length,
  ...over,
});

const brandNew = (): Progress =>
  progress({
    highlights: {
      streak_days: 0,
      longest_streak_days: 0,
      practised_today: false,
      words_learned: 0,
      words_new_this_month: 0,
      words_strong: 0,
      minutes_this_month: 0,
      goal_days_this_month: 0,
      daily_goal_min: 10,
      xp_week: 0,
      answers: 0,
      accepted: 0,
    },
    calendar: calendar(),
    week: ["23", "24", "25", "26", "27", "28", "29"].map((d) => ({ date: `2026-11-${d}`, xp: 0, minutes: 0 })),
    skills: ["reading", "recall", "listening", "spelling", "matching"].map((id) => skill(id as Skill["id"], 0, null)),
    weakest_skill: null,
    units: [
      { id: "sw.u01", title: "Greetings", lessons_total: 2, lessons_done: 0, state: "current" },
      { id: "sw.u02", title: "At the market", lessons_total: 2, lessons_done: 0, state: "locked" },
    ],
    current_lesson: { id: "sw.u01.l01", title: "Saying hello", unit_id: "sw.u01", est_minutes: 5 },
    reviews_due: 0,
    words: [],
    words_total: 0,
  });

const enrolment = (lang: string): Enrolment => ({ lang, goal: "family", daily_min: 10, level: "new", created_at: "2026-11-20T09:00:00Z" });
const user = { kind: "user" as const, enrolments: [enrolment("sw")] };
const guest = { kind: "guest" as const, enrolments: [enrolment("sw")] };

describe("progress helpers", () => {
  it("lays the month out Monday first, padding before the 1st and after the last day", () => {
    const weeks = calendarWeeks(calendar());
    expect(weeks).toHaveLength(6);
    expect(weeks[0]!.slice(0, 6)).toEqual([null, null, null, null, null, null]);
    expect(weeks[0]![6]!.date).toBe("2026-11-01");
    expect(weeks[5]![0]!.date).toBe("2026-11-30");
    expect(weeks[5]!.slice(1)).toEqual([null, null, null, null, null, null]);
    expect(weeks.every((w) => w.length === 7)).toBe(true);
    expect(monthName(TODAY)).toBe("November");
  });

  it("names each day's state in words: none, practised, goal met, still to come", () => {
    const days = calendar({ 3: 4, 4: 12 });
    expect(dayState(days[2]!, TODAY)).toBe("practised");
    expect(dayState(days[3]!, TODAY)).toBe("goal");
    expect(dayState(days[4]!, TODAY)).toBe("none");
    expect(dayState(days[25]!, TODAY)).toBe("future");
    expect(dayLabel(days[2]!, TODAY)).toBe("Tuesday 3 November: practised, 4 minutes");
    expect(dayLabel(days[3]!, TODAY)).toBe("Wednesday 4 November: goal met, 12 minutes");
    expect(dayLabel(days[4]!, TODAY)).toBe("Thursday 5 November: no practice");
    expect(dayLabel(days[23]!, TODAY)).toBe("Tuesday 24 November, today: no practice");
    expect(dayLabel(days[29]!, TODAY)).toBe("Monday 30 November: still to come");
  });

  it("scales the week's bars to its best day and marks today", () => {
    const bars = weekBars(progress().week, TODAY);
    expect(bars.map((b) => b.height)).toEqual([100, 76, 0, 0, 0, 0, 0]);
    expect(bars[1]).toMatchObject({ short: "Today", long: "Tuesday", today: true, future: false });
    expect(bars[2]!.future).toBe(true);
    expect(weekBars([{ date: TODAY, xp: 1, minutes: 1 }, { date: "2026-11-25", xp: 500, minutes: 1 }], TODAY)[0]!.height).toBe(6);
  });

  it("practice action: review when words are due (listening mode for listening skills), else the next lesson, else the path", () => {
    expect(practiceAction(progress())).toEqual({ href: "/review?lang=sw", label: "Review now" });
    expect(practiceAction(progress(), "spelling")).toEqual({ href: "/review?lang=sw&mode=listening", label: "Practise listening" });
    expect(practiceAction(progress({ reviews_due: 0 }), "listening")).toEqual({ href: "/lesson/sw.u02.l02", label: "Next lesson: How much is it?" });
    expect(practiceAction(progress({ reviews_due: 0, current_lesson: null }))).toEqual({ href: "/learn?lang=sw", label: "Back to your path" });
  });

  it("the weakest-skill tip only when the API names a measured skill", () => {
    expect(skillTip(progress())?.text).toMatch(/^Spelling is your weakest skill/);
    expect(skillTip(progress())?.action.href).toBe("/review?lang=sw&mode=listening");
    expect(skillTip(progress({ weakest_skill: null }))).toBeNull();
    expect(skillTip(progress({ weakest_skill: "matching" }))).toBeNull(); // matching has no score
  });

  it("skill values say when there aren't enough answers yet", () => {
    expect(skillValue(skill("reading", 20, 0.9))).toEqual({ value: "90%", detail: "of 20 answers" });
    expect(skillValue(skill("matching", 2, null))).toEqual({ value: "Not yet", detail: "2 of 5 answers" });
    expect(skillValue(skill("matching", 1, null)).detail).toBe("1 of 5 answers");
    expect(skillValue(skill("matching", 0, null)).detail).toBe("No answers yet");
  });

  it("sorts words weakest first, by next review, or A to Z", () => {
    const shuffled = [WORDS[3]!, WORDS[0]!, WORDS[4]!, WORDS[2]!, WORDS[1]!];
    expect(sortWords(shuffled, "strength").map((w) => w.lexeme.id)).toEqual(WORDS.map((w) => w.lexeme.id));
    expect(sortWords(shuffled, "due").map((w) => w.lexeme.text)).toEqual(["Kwaheri", "Asante", "Ndiyo", "Habari yako?", "Karibu"]);
    expect(sortWords(shuffled, "word").map((w) => w.lexeme.text)).toEqual(["Asante", "Habari yako?", "Karibu", "Kwaheri", "Ndiyo"]);
    expect(parseSort("due")).toBe("due");
    expect(parseSort(["word"])).toBe("strength");
    expect(parseSort(undefined)).toBe("strength");
  });

  it("next review reads in the learner's local days", () => {
    const tz = "Africa/Nairobi";
    expect(nextReview(at(-1), NOW, TODAY, tz)).toBe("Due now");
    expect(nextReview(at(0.004), NOW, TODAY, tz)).toBe("Today");
    expect(nextReview("2026-11-25T08:00:00Z", NOW, TODAY, tz)).toBe("Tomorrow");
    // 21:30Z on the 24th is 00:30 on the 25th in Nairobi: tomorrow there, today in UTC.
    expect(nextReview("2026-11-24T21:30:00Z", NOW, TODAY, tz)).toBe("Tomorrow");
    expect(nextReview("2026-11-24T21:30:00Z", NOW, TODAY, "UTC")).toBe("Today");
    expect(nextReview(at(3), NOW, TODAY, tz)).toBe("In 3 days");
    expect(nextReview(at(21), NOW, TODAY, tz)).toBe("15 Dec");
    expect(localDate("2026-11-24T21:30:00Z", "Not/AZone")).toBe("2026-11-24");
  });

  it("unit notes: complete, n of m, unlocks after the unit before", () => {
    const [done, current, locked] = progress().units;
    expect(unitNote(done!, 0)).toBe("Complete · review keeps it fresh");
    expect(unitNote(current!, 1)).toBe("1 of 2 lessons");
    expect(unitNote(locked!, 2)).toBe("Unlocks after Unit 2");
  });

  it("tiles: honest numbers, singular and plural", () => {
    const t = tiles(progress(), "Kiswahili");
    expect(t.map((x) => [x.label, x.value, x.detail])).toEqual([
      ["Streak", "3 days", "Longest: 5 days"],
      ["Words learned", "5", "+4 this month"],
      ["Minutes this month", "41", "Goal 10 min/day · met 2 days"],
      ["Answers right", "85%", "of 40 answers in Kiswahili"],
    ]);
    const fresh = tiles(brandNew(), "Kiswahili");
    expect(fresh.map((x) => x.value)).toEqual(["0 days", "0", "0", "None yet"]);
    expect(fresh[1]!.detail).toBe("None yet in Kiswahili");
    expect(isBrandNew(brandNew())).toBe(true);
    expect(isBrandNew(progress())).toBe(false);
  });

  it("hrefs keep the language", () => {
    expect(progressHref("kln-nandi")).toBe("/progress?lang=kln-nandi");
    expect(progressHref("sw", { sort: "due", words: "all" })).toBe("/progress?lang=sw&sort=due&words=all");
  });
});

describe("navigation", () => {
  it("Progress is live in the sidebar (with the language) and not a phone tab", () => {
    const nav = appNav("progress", 2, "sw");
    const item = nav.sidebar.find((i) => i.label === "Progress")!;
    expect(item).toMatchObject({ href: "/progress?lang=sw", active: true, soon: false });
    expect(nav.tabs.map((t) => t.label)).toEqual(["Learn", "Review", "Lexicon", "Profile"]);
  });
});

describe("<ProgressView>", () => {
  it("a returning learner: tiles, calendar, skills and tip, week, units and words", () => {
    render(<ProgressView me={user} progress={progress()} />);
    expect(screen.getByRole("heading", { level: 1, name: "Your progress" })).toBeTruthy();
    const side = screen.getByRole("navigation", { name: "App" });
    expect(within(side).getByRole("link", { name: "Progress" }).getAttribute("aria-current")).toBe("page");

    // Tiles.
    expect(screen.getByText("3 days")).toBeTruthy();
    expect(screen.getByText("+4 this month")).toBeTruthy();
    expect(screen.getByText("85%")).toBeTruthy();

    // The calendar is a table with a text alternative per day.
    const cal = screen.getByRole("table", { name: /Your practice in November 2026/ });
    expect(within(cal).getAllByRole("columnheader").map((th) => th.textContent)).toEqual(["MMonday", "TTuesday", "WWednesday", "TThursday", "FFriday", "SSaturday", "SSunday"]);
    expect(within(cal).getByText("Wednesday 4 November: goal met, 12 minutes")).toBeTruthy();
    expect(within(cal).getByText("Tuesday 24 November, today: practised, 5 minutes")).toBeTruthy();
    expect(cal.querySelector('[data-date="2026-11-24"]')?.hasAttribute("data-today")).toBe(true);

    // Skills: five scored types plus Speaking, not scored; the tip links to a real page.
    const skills = screen.getByRole("heading", { level: 2, name: "Skills" }).closest("section")!;
    expect(within(skills).getByText("90%")).toBeTruthy();
    expect(within(skills).getAllByText("Not yet")).toHaveLength(1);
    expect(within(skills).getByText("2 of 5 answers")).toBeTruthy();
    expect(within(skills).getByText("Not scored")).toBeTruthy();
    expect(within(skills).getByRole("link", { name: "Practise listening" }).getAttribute("href")).toBe("/review?lang=sw&mode=listening");

    // XP week: each day's value in words.
    const xp = screen.getByRole("list", { name: "XP this week" });
    expect(within(xp).getAllByRole("listitem")).toHaveLength(7);
    expect(within(xp).getByText("Tuesday (today): 25 XP")).toBeTruthy();
    expect(within(xp).getByText("Wednesday: still to come")).toBeTruthy();

    // Units: done / current (with the next lesson) / locked.
    expect(screen.getByText("Complete · review keeps it fresh")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Continue: How much is it?" }).getAttribute("href")).toBe("/lesson/sw.u02.l02");
    expect(screen.getByText("Unlocks after Unit 2")).toBeTruthy();

    // Words: weakest first, linked to their word pages, with strength and next review.
    const table = screen.getByRole("table", { name: /Your Kiswahili words, weakest first/ });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((r) => within(r).getAllByRole("link")[0]!.textContent)).toEqual(["Kwaheri", "Asante", "Ndiyo", "Habari yako?", "Karibu"]);
    expect(within(rows[0]!).getByRole("link", { name: "Kwaheri" }).getAttribute("href")).toBe("/lexicon/sw.kwaheri");
    expect(within(rows[0]!).getByRole("link", { name: "Kwaheri" }).getAttribute("lang")).toBe("sw");
    expect(rows[0]!.textContent).toContain("Weak, 41% chance you'd recall it");
    expect(rows[0]!.textContent).toContain("Due now");
    expect(rows[2]!.textContent).toContain("Learning");
    expect(rows[3]!.textContent).toContain("In 3 days");
    const sortHeader = within(table).getByRole("columnheader", { name: "Memory strength" });
    expect(sortHeader.getAttribute("aria-sort")).toBe("ascending");
    expect(within(table).getByRole("link", { name: "Next review" }).getAttribute("href")).toBe("/progress?lang=sw&sort=due#words");
    expect(screen.getByRole("link", { name: "Review the 2 words that are due →" }).getAttribute("href")).toBe("/review?lang=sw");
    expect(screen.queryByRole("link", { name: /Show all/ })).toBeNull();
    // Signed in: no save prompt, no start card.
    expect(screen.queryByRole("heading", { name: "Save your progress" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Your progress starts with your first lesson" })).toBeNull();
  });

  it("pages the words table and keeps the sort in Show all", () => {
    const many = Array.from({ length: 25 }, (_, i) => word(`sw.w${i}`, `w${String(i).padStart(2, "0")}`, "x", i / 25, "weak", 1));
    render(<ProgressView me={user} progress={progress({ words: many, words_total: 25 })} sort="due" />);
    const table = screen.getByRole("table", { name: /soonest review first: 20 of 25/ });
    expect(within(table).getAllByRole("row")).toHaveLength(21);
    expect(within(table).getByRole("columnheader", { name: "Next review" }).getAttribute("aria-sort")).toBe("ascending");
    expect(screen.getByRole("link", { name: "Show all 25 words" }).getAttribute("href")).toBe("/progress?lang=sw&sort=due&words=all#words");
    cleanup();
    render(<ProgressView me={user} progress={progress({ words: many, words_total: 25 })} allWords />);
    expect(within(screen.getByRole("table", { name: /words, weakest first/ })).getAllByRole("row")).toHaveLength(26);
    expect(screen.queryByRole("link", { name: /Show all/ })).toBeNull();
  });

  it("a brand-new learner gets one next step and empty states, not empty charts", () => {
    render(<ProgressView me={guest} progress={brandNew()} />);
    const start = screen.getByRole("heading", { name: "Your progress starts with your first lesson" }).closest("section")!;
    expect(within(start).getByRole("link", { name: "Start lesson · 5 min" }).getAttribute("href")).toBe("/lesson/sw.u01.l01");
    expect(screen.getByText("No XP yet this week. Each lesson you finish earns some.")).toBeTruthy();
    expect(screen.getByText(/Words you learn in Kiswahili show up here/)).toBeTruthy();
    expect(screen.queryByRole("table", { name: /words/ })).toBeNull();
    expect(screen.queryByText(/is your weakest skill/)).toBeNull();
    // A brand-new guest has nothing to save yet.
    expect(screen.queryByRole("heading", { name: "Save your progress" })).toBeNull();
  });

  it("a guest with progress is asked to save it", () => {
    render(<ProgressView me={guest} progress={progress()} />);
    const save = screen.getByRole("heading", { name: "Save your progress" }).closest("section")!;
    expect(within(save).getByRole("link", { name: "Save progress" }).getAttribute("href")).toBe("/save");
  });

  it("several languages: the switcher links to /progress per language and activity says it counts all of them", () => {
    render(<ProgressView me={{ kind: "user", enrolments: [enrolment("sw"), enrolment("kln-nandi")] }} progress={progress()} />);
    const list = screen.getByRole("list", { name: "Your languages" });
    expect(within(list).getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href"), a.getAttribute("aria-current")])).toEqual([
      ["Kiswahili", "/progress?lang=sw", "page"],
      ["Nandi", "/progress?lang=kln-nandi", null],
    ]);
    expect(screen.getByText(/in all your languages/)).toBeTruthy();
    expect(screen.getByText("58 XP · all languages")).toBeTruthy();
  });

  it("has no axe violations (returning and brand-new)", async () => {
    for (const p of [progress(), brandNew()]) {
      const { container, unmount } = render(<ProgressView me={guest} progress={p} />);
      const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
      expect(results.violations.map((v) => v.id)).toEqual([]);
      unmount();
    }
  });
});
