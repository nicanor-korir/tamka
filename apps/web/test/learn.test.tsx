import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, describe, expect, it } from "vitest";
import { LearnView } from "@/app/learn/LearnView";
import { dailyGoal, flattenPath, isNewLearner, lockedReason, lockedUnitReason, pickLanguage, startHere, streakMessage, unitProgress, visibleUnits } from "@/lib/learn/path";
import type { CoursePath, Enrolment, KeyPhrase, PathStats, PhraseOfTheDay } from "@/lib/learn/types";

afterEach(cleanup);

const stats = (over: Partial<PathStats> = {}): PathStats => ({
  streak_days: 0,
  xp_week: 0,
  reviews_due: 0,
  practised_today: false,
  minutes_today: 0,
  goal_met_today: false,
  daily_min: 10,
  ...over,
});

/** Key phrases as the API derives them from content/ (verified lexemes). */
const phrase = (id: string, text: string, gloss_en: string, over: Partial<KeyPhrase> = {}): KeyPhrase => ({ id, text, gloss_en, trust: "verified", audio_url: null, audio_source: null, ...over });
const HABARI = phrase("sw.habari_yako", "Habari yako?", "How are you? (lit. your news?)");
const UNAITWA = phrase("sw.unaitwa_nani", "Unaitwa nani?", "What is your name?");

const course = (over: Partial<PathStats> = {}): CoursePath => ({
  units: [
    {
      id: "sw.u01",
      title: "Greetings",
      subtitle: "Hello, how are you, thank you, goodbye",
      has_guidebook: true,
      word_count: 11,
      lessons: [
        { id: "sw.u01.l01", title: "Saying hello", state: "done", est_minutes: 5, key_phrase: HABARI },
        { id: "sw.u01.l02", title: "Names, yes and no", state: "current", est_minutes: 5, key_phrase: UNAITWA },
      ],
    },
    {
      id: "sw.u02",
      title: "At the market",
      subtitle: "Numbers, prices and buying",
      has_guidebook: true,
      word_count: 7,
      lessons: [
        { id: "sw.u02.l01", title: "Numbers 1–5", state: "locked", est_minutes: 5, key_phrase: phrase("sw.mbili", "mbili", "two") },
        { id: "sw.u02.l02", title: "How much is it?", state: "locked", est_minutes: 5, key_phrase: phrase("sw.bei_gani", "Bei gani?", "How much is it?") },
      ],
    },
  ],
  stats: stats(over),
});

/** A brand-new learner: nothing done, lesson 1 current. */
const fresh = (): CoursePath => {
  const c = course();
  c.units[0]!.lessons = [
    { ...c.units[0]!.lessons[0]!, state: "current" },
    { ...c.units[0]!.lessons[1]!, state: "locked" },
  ];
  return c;
};

const enrolment = (lang: string, created_at: string): Enrolment => ({ lang, goal: "family", daily_min: 10, level: "new", created_at });

describe("path helpers", () => {
  it("flattens the course with numbers, previous lessons across units and a zig-zag", () => {
    const nodes = flattenPath(course());
    expect(nodes.map((n) => [n.lesson.id, n.number, n.previous?.id ?? null])).toEqual([
      ["sw.u01.l01", 1, null],
      ["sw.u01.l02", 2, "sw.u01.l01"],
      ["sw.u02.l01", 1, "sw.u01.l02"],
      ["sw.u02.l02", 2, "sw.u02.l01"],
    ]);
    expect(nodes.map((n) => n.offset)).toEqual([0, -70, -100, -70]);
  });

  it("shows started units, then the next one as a locked preview, then nothing", () => {
    const c = course();
    const third = { ...c.units[1]!, id: "sw.u03", title: "Later" };
    const { units, preview } = visibleUnits({ ...c, units: [...c.units, third] });
    expect(units.map((u) => u.id)).toEqual(["sw.u01"]);
    expect(preview?.unit.id).toBe("sw.u02");
    expect(preview?.previous?.id).toBe("sw.u01");
    const allDone = { ...c, units: [c.units[0]!] };
    expect(visibleUnits(allDone)).toEqual({ units: allDone.units, preview: null });
    expect(lockedUnitReason(null, 1)).toBe("Finish the units before this one to unlock its 1 lesson.");
  });

  it("unit progress and size for the banner", () => {
    expect(unitProgress(course().units[0]!).text).toBe("1 of 2 lessons · 11 words");
    expect(unitProgress({ ...course().units[1]!, word_count: 0 }).text).toBe("0 of 2 lessons");
  });

  it("a new learner starts with lesson 1 and its first phrase", () => {
    expect(isNewLearner(course())).toBe(false);
    expect(isNewLearner(fresh())).toBe(true);
    expect(startHere(fresh())).toEqual({ lesson: fresh().units[0]!.lessons[0], phrase: HABARI });
  });

  it("explains a lock with the previous lesson", () => {
    expect(lockedReason({ id: "a", title: "Saying hello", state: "current", est_minutes: 5 })).toBe("Finish “Saying hello” to unlock this lesson.");
    expect(lockedReason(null)).toBe("Finish the lessons before this one to unlock it.");
  });

  it("picks the requested enrolled language, else the newest enrolment", () => {
    const es = [enrolment("sw", "2026-11-01T00:00:00Z"), enrolment("ki", "2026-11-20T00:00:00Z")];
    expect(pickLanguage(es, "sw")).toBe("sw");
    expect(pickLanguage(es, "kln-nandi")).toBe("ki");
    expect(pickLanguage(es)).toBe("ki");
    expect(pickLanguage([])).toBeNull();
    // M8-03: the main course from /settings, while it's still enrolled.
    expect(pickLanguage(es, null, "sw")).toBe("sw");
    expect(pickLanguage(es, "ki", "sw")).toBe("ki");
    expect(pickLanguage(es, null, "kln-nandi")).toBe("ki");
  });

  it("streak copy: a lesson or review today counts; it celebrates, encourages, and never shames", () => {
    expect(streakMessage(stats({ practised_today: true, streak_days: 4 }))).toEqual({
      tone: "success",
      title: "Practised today",
      text: "That's 4 days in a row. See you tomorrow.",
    });
    // A short lesson keeps the streak even when the minutes goal isn't met.
    expect(streakMessage(stats({ practised_today: true, streak_days: 1, minutes_today: 2 })).text).toBe("Nice work. See you tomorrow.");
    expect(streakMessage(stats({ streak_days: 3 }))).toMatchObject({ title: "3-day streak", text: "Finish a lesson or a review today to keep it going." });
    expect(streakMessage(stats({ xp_week: 30 })).text).toBe("Pick up where you left off. One lesson today starts a new streak.");
    expect(streakMessage(stats()).title).toBe("Start your streak");
    for (const s of [stats(), stats({ xp_week: 5 }), stats({ streak_days: 2 }), stats({ practised_today: true, streak_days: 1 })]) {
      const m = streakMessage(s);
      expect(`${m.title} ${m.text}`).not.toMatch(/lost|broke|failed|oops|shame|!/i);
    }
  });

  it("daily goal ring: today's minutes against daily_min, with a text equivalent", () => {
    expect(dailyGoal(stats({ minutes_today: 6 }))).toEqual({
      value: 6,
      max: 10,
      label: "6 of 10 minutes today",
      title: "Daily goal: 10 minutes",
      text: "4 minutes to close the ring.",
      met: false,
    });
    expect(dailyGoal(stats({ minutes_today: 9 })).text).toBe("1 minute to close the ring.");
    expect(dailyGoal(stats()).text).toBe("Lessons and reviews both fill the ring.");
    const over = dailyGoal(stats({ minutes_today: 14, goal_met_today: true, daily_min: 5 }));
    expect([over.value, over.max, over.label, over.met]).toEqual([5, 5, "14 of 5 minutes today", true]);
    expect(over.text).toBe("Ring closed. Anything more is a bonus.");
  });
});

describe("<LearnView>", () => {
  const me = { kind: "guest" as const, enrolments: [enrolment("sw", "2026-11-01T00:00:00Z"), enrolment("ki", "2026-11-02T00:00:00Z")] };

  it("M8-03b: says why the learner is learning this course, and where to change it", () => {
    const { unmount } = render(<LearnView me={me} lang="sw" path={course()} />);
    const line = document.querySelector("[data-reason]")!;
    expect(line.textContent).toBe("You're learning Kiswahili for family and heritage. Change");
    expect(screen.getByRole("link", { name: "Change why you're learning" }).getAttribute("href")).toBe("/settings#learning");
    unmount();
    const other = { ...me, enrolments: [{ ...enrolment("sw", "2026-11-01T00:00:00Z"), goal: "other" as const }] };
    render(<LearnView me={other} lang="sw" path={course()} />);
    expect(document.querySelector("[data-reason]")).toBeNull();
  });

  it("renders done, current and locked nodes with links to lessons", async () => {
    const { container } = render(<LearnView me={me} lang="sw" path={course({ streak_days: 2, xp_week: 34 })} />);
    expect(screen.getByRole("heading", { level: 1, name: "Your Kiswahili path" })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 2, name: "Greetings" })).toBeTruthy();
    expect(screen.getByText("Kiswahili · Unit 2")).toBeTruthy();

    const done = screen.getByRole("link", { name: "Saying hello, completed" });
    expect(done.getAttribute("href")).toBe("/lesson/sw.u01.l01");
    const current = screen.getByRole("link", { name: "Names, yes and no, start lesson" });
    expect(current.getAttribute("href")).toBe("/lesson/sw.u01.l02");
    expect(screen.getByText("Lesson 2 · 5 min")).toBeTruthy();
    // Each node shows its key phrase, in the language (design pass item 6).
    expect(screen.getByText("Habari yako?").getAttribute("lang")).toBe("sw");
    expect(screen.getByText("Unaitwa nani?")).toBeTruthy();
    // Nodes in a unit are joined by a line to the next one; the last has none.
    const wraps = container.querySelectorAll('[aria-label="Greetings lessons"] > li');
    expect([...wraps].map((li) => li.hasAttribute("data-link"))).toEqual([true, false]);
    // The banner says how far through the unit you are and how many words it teaches.
    expect(screen.getByText("1 of 2 lessons · 11 words")).toBeTruthy();
    // The next unit is a locked preview: title, lock and its locked lessons (so the page isn't empty).
    expect(screen.getByRole("heading", { level: 2, name: "At the market" })).toBeTruthy();
    expect(screen.getByText("Finish “Greetings” to unlock its 2 lessons.")).toBeTruthy();
    expect(screen.getByRole("list", { name: "At the market lessons" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Numbers 1–5, locked" })).toBeTruthy();
    expect(screen.getByText("Bei gani?")).toBeTruthy();
    // Guidebook links for units with guidebook_md.
    expect(screen.getByRole("link", { name: "Guidebook: Greetings" }).getAttribute("href")).toBe("/learn/unit/sw.u01/guide");
    expect(screen.getByRole("link", { name: "Guidebook: At the market" }).getAttribute("href")).toBe("/learn/unit/sw.u02/guide");

    expect(container.querySelector(".tk-stat.streak")?.textContent).toBe("2 day streak");
    expect(container.querySelector(".tk-stat.xp")?.parentElement?.textContent).toBe("34 XP this week");
    expect(screen.getByRole("heading", { name: "2-day streak" })).toBeTruthy();

    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });

  it("locked nodes explain why on tap, and Escape closes the explanation", async () => {
    const fresh = course();
    fresh.units[0]!.lessons = [
      { id: "sw.u01.l01", title: "Saying hello", state: "current", est_minutes: 5 },
      { id: "sw.u01.l02", title: "Names, yes and no", state: "locked", est_minutes: 5 },
    ];
    render(<LearnView me={me} lang="sw" path={fresh} />);
    const node = screen.getByRole("button", { name: "Names, yes and no, locked" });
    expect(node.getAttribute("aria-disabled")).toBeNull();
    expect(node.getAttribute("aria-expanded")).toBe("false");
    node.focus();
    expect(document.activeElement).toBe(node);

    // Enter or Space on a focused <button> fires click.
    fireEvent.click(node);
    expect(node.getAttribute("aria-expanded")).toBe("true");
    const id = node.getAttribute("aria-describedby")!;
    const explanation = document.getElementById(id)!;
    expect(explanation.getAttribute("role")).toBe("status");
    expect(explanation.textContent).toBe("Finish “Saying hello” to unlock this lesson.");

    await act(async () => {
      fireEvent.keyDown(document, { key: "Escape" });
    });
    expect(node.getAttribute("aria-expanded")).toBe("false");
    expect(explanation.textContent).toBe("");
    expect(document.activeElement).toBe(node);

    fireEvent.click(node);
    await act(async () => {
      fireEvent.pointerDown(document.body);
    });
    expect(node.getAttribute("aria-expanded")).toBe("false");
  });

  it("navigation: Learn is current, Review is live with its due count, unbuilt routes say Soon, Talk is hidden", () => {
    render(<LearnView me={me} lang="sw" path={course({ reviews_due: 3 })} />);
    const side = screen.getByRole("navigation", { name: "App" });
    expect(within(side).getAllByRole("link").map((a) => a.textContent)).toEqual(["Learn", "Review", "Lexicon", "Progress", "Profile"]);
    expect(within(side).getByRole("link", { name: "Lexicon" }).getAttribute("href")).toBe("/lexicon");
    expect(within(side).getByRole("link", { name: "Review, 3 due" }).getAttribute("href")).toBe("/review?lang=sw");
    expect(within(side).getByRole("link", { name: "Progress" }).getAttribute("href")).toBe("/progress?lang=sw");
    // Profile is live since M8-03: /settings.
    expect(within(side).getByRole("link", { name: "Profile" }).getAttribute("href")).toBe("/settings");
    expect(within(side).queryAllByText("Soon")).toHaveLength(0);
    // Phones have no Progress tab (Mobile home artboard): the streak and XP link there instead.
    expect(screen.getByRole("link", { name: /^Your progress:/ }).getAttribute("href")).toBe("/progress?lang=sw");
    const tabs = screen.getByRole("navigation", { name: "Tabs" });
    expect(within(tabs).getByRole("link", { name: "Learn" }).getAttribute("aria-current")).toBe("page");
    expect(within(tabs).getByRole("link", { name: "Review, 3 due" }).querySelector(".tk-count")?.getAttribute("data-count")).toBe("3");
    expect(screen.queryByText("Talk")).toBeNull();
  });

  it("language switcher lists enrolled languages as links, plus Add a language", () => {
    render(<LearnView me={me} lang="sw" path={course()} />);
    const list = screen.getByRole("list", { name: "Your languages" });
    const links = within(list).getAllByRole("link");
    expect(links.map((a) => [a.textContent, a.getAttribute("href"), a.getAttribute("aria-current")])).toEqual([
      ["Kiswahili", "/learn?lang=sw", "page"],
      ["Gĩkũyũ", "/learn?lang=ki", null],
    ]);
    expect(screen.getByRole("link", { name: "Add a language" }).getAttribute("href")).toBe("/start");
  });

  it("reviews card: 0 says so; due words show the same total as the nav badge", () => {
    const { unmount } = render(<LearnView me={me} lang="sw" path={course()} />);
    expect(screen.getByRole("heading", { name: "No reviews due" })).toBeTruthy();
    unmount();
    render(<LearnView me={me} lang="sw" path={course({ reviews_due: 18 })} />);
    expect(screen.getByRole("heading", { name: "18 words to review" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Review now" }).getAttribute("href")).toBe("/review?lang=sw");
  });

  it("practised today shows the success state; the minutes ring is its own card", () => {
    render(<LearnView me={me} lang="sw" path={course({ practised_today: true, streak_days: 5, minutes_today: 6 })} />);
    expect(screen.getByRole("heading", { name: "Practised today" })).toBeTruthy();
    expect(screen.getByText("That's 5 days in a row. See you tomorrow.")).toBeTruthy();
    expect(screen.getByRole("heading", { level: 2, name: "Daily goal: 10 minutes" })).toBeTruthy();
    expect(screen.getByRole("img", { name: "6 of 10 minutes today" })).toBeTruthy();
    expect(screen.getByText("4 minutes to close the ring.")).toBeTruthy();
  });

  it("a brand-new learner gets one Start here card, not empty stats cards", async () => {
    const { container } = render(<LearnView me={me} lang="sw" path={fresh()} />);
    const start = screen.getByRole("region", { name: "Start here" });
    expect(within(start).getByText("Lesson 1 · Saying hello")).toBeTruthy();
    expect(within(start).getByText("Habari yako?").getAttribute("lang")).toBe("sw");
    expect(within(start).getByText("How are you? (lit. your news?)")).toBeTruthy();
    expect(within(start).getByText("No audio yet")).toBeTruthy();
    expect(within(start).getByRole("link", { name: "Start lesson · 5 min" }).getAttribute("href")).toBe("/lesson/sw.u01.l01");
    for (const heading of ["Start your streak", "Daily goal: 10 minutes", "No reviews due", "Save your progress"]) {
      expect(screen.queryByRole("heading", { name: heading })).toBeNull();
    }
    expect(container.querySelector('[data-new]')).not.toBeNull();
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });

  it("Start here plays the phrase when it has a clip", () => {
    const c = fresh();
    c.units[0]!.lessons[0]!.key_phrase = { ...HABARI, audio_url: "https://audio.example/habari.opus", audio_source: "synthetic" };
    render(<LearnView me={me} lang="sw" path={c} />);
    expect(within(screen.getByRole("region", { name: "Start here" })).getByRole("button", { name: "Play Habari yako? (synthetic voice)" })).toBeTruthy();
  });

  it("phrase of the day: a verified phrase with its gloss, audio and word page, for everyone", () => {
    const today: PhraseOfTheDay = { date: "2026-11-23", lang: "sw", phrase: phrase("sw.karibu", "Karibu", "welcome; you're welcome"), lesson_id: "sw.u01.l01" };
    const { unmount } = render(<LearnView me={me} lang="sw" path={course()} phrase={today} />);
    const card = screen.getByRole("region", { name: "Phrase of the day" });
    expect(within(card).getByText("Karibu").getAttribute("lang")).toBe("sw");
    expect(within(card).getByText("welcome; you're welcome")).toBeTruthy();
    expect(within(card).getByText("No audio yet")).toBeTruthy();
    expect(within(card).getByText("Native-verified")).toBeTruthy();
    expect(within(card).getByRole("link", { name: "Word page: Karibu" }).getAttribute("href")).toBe("/lexicon/sw.karibu");
    unmount();
    // On day one it can be the Start here phrase: shown once.
    render(<LearnView me={me} lang="sw" path={fresh()} phrase={{ ...today, phrase: HABARI }} />);
    expect(screen.queryByRole("region", { name: "Phrase of the day" })).toBeNull();
  });

  it("guests with progress are invited to save it; users aren't", () => {
    const { unmount } = render(<LearnView me={me} lang="sw" path={course()} />);
    expect(screen.getByRole("link", { name: "Save progress" }).getAttribute("href")).toBe("/save");
    unmount();
    render(<LearnView me={{ ...me, kind: "user" }} lang="sw" path={course()} />);
    expect(screen.queryByRole("link", { name: "Save progress" })).toBeNull();
  });

  it("signed-in learners can sign out (shared devices); guests have nothing to sign out of", () => {
    const { unmount } = render(<LearnView me={me} lang="sw" path={course()} />);
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
    unmount();
    render(<LearnView me={{ ...me, kind: "user", email: "learner@example.com" }} lang="sw" path={course()} />);
    const account = screen.getByRole("region", { name: "Account" });
    expect(within(account).getByText("Signed in as learner@example.com")).toBeTruthy();
    expect(within(account).getByRole("button", { name: "Sign out" })).toBeTruthy();
    expect(within(account).getByRole("status")).toBeTruthy();
  });
});
