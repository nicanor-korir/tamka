import { Icon, Sidebar, TabBar } from "@tamka/ui";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import { langColorStyle, langTagFor } from "@/lib/languages";
import { appNav } from "@/lib/learn/nav";
import type { Me } from "@/lib/learn/types";
import { languageName } from "@/lib/lesson/language";
import type { Progress } from "@/lib/progress/types";
import {
  SKILL_COPY,
  WEEKDAYS,
  WORDS_PAGE,
  calendarWeeks,
  dayLabel,
  dayState,
  isBrandNew,
  monthName,
  nextReview,
  percent,
  practiceAction,
  progressHref,
  skillTip,
  skillValue,
  sortWords,
  tiles,
  unitNote,
  weekBars,
  type WordSort,
} from "@/lib/progress/view";
import { reviewHref } from "@/lib/review/api";
import { LEARNING_TONE, STATE_LABEL, STRENGTH_LABEL, STRENGTH_TONE } from "@/lib/review/summary";
import styles from "./progress.module.css";

export interface ProgressViewProps {
  me: Pick<Me, "kind" | "enrolments">;
  progress: Progress;
  /** Words table order (`?sort=`): weakest first by default. */
  sort?: WordSort;
  /** `?words=all`: every word instead of the first page. */
  allWords?: boolean;
}

/**
 * Progress (design/SCREENS.md → Progress; the "Progress — streak, skills & words" artboard).
 * Server-rendered with no client JS. Charts are HTML and CSS drawn with tokens; each has a text
 * equivalent (a table for the calendar, labelled bars, visible numbers), never colour alone.
 * Activity (streak, calendar, minutes, XP) counts every language, like the streak on /learn;
 * words, skills, accuracy and units are this language's.
 */
export function ProgressView({ me, progress: p, sort = "strength", allWords = false }: ProgressViewProps) {
  const name = languageName(p.lang);
  const tag = langTagFor(p.lang);
  const nav = appNav("progress", p.reviews_due, p.lang);
  const fresh = isBrandNew(p);
  const allLanguages = me.enrolments.length > 1;

  return (
    <div className={styles.layout}>
      <header className={styles.sidebar}>
        <Logo size="sm" />
        <Sidebar items={nav.sidebar} label="App" />
      </header>

      <main id="main" className={styles.main}>
        <div className={styles.head}>
          <h1 className={styles.title}>Your progress</h1>
          <LanguageSwitcher current={p.lang} enrolled={me.enrolments.map((e) => e.lang)} />
        </div>

        {fresh ? <StartCard progress={p} /> : null}
        {me.kind === "guest" && !fresh ? (
          <section className={styles.save} aria-labelledby="save-title">
            <div>
              <h2 id="save-title" className={styles.cardTitle}>
                Save your progress
              </h2>
              <p>You&apos;re learning as a guest, so your progress lives in this browser. Add your email to keep it on any device.</p>
            </div>
            <Link className="tk-btn" href="/save">
              Save progress
            </Link>
          </section>
        ) : null}

        <h2 className="visually-hidden">Highlights</h2>
        <dl className={styles.tiles}>
          {tiles(p, name).map((t) => (
            <div key={t.id} className={`tk-card ${styles.tile}`} data-tile={t.id}>
              <dt className={styles.tileLabel}>
                {t.id === "streak" ? <Icon name="flame" /> : null}
                {t.label}
              </dt>
              <dd className={styles.tileValue}>{t.value}</dd>
              <dd className={styles.tileDetail} data-positive={t.positive || undefined}>
                {t.detail}
              </dd>
            </div>
          ))}
        </dl>

        <div className={styles.grid}>
          <Calendar progress={p} allLanguages={allLanguages} />
          <Skills progress={p} languageName={name} allLanguages={allLanguages} />
        </div>

        <Units progress={p} languageName={name} />
        <Words progress={p} languageName={name} lang={tag} sort={sort} all={allWords} />
      </main>

      <div className={styles.tabbar}>
        <TabBar items={nav.tabs} label="Tabs" />
      </div>
    </div>
  );
}

/** A brand-new learner: one clear next step instead of empty charts. */
function StartCard({ progress: p }: { progress: Progress }) {
  const action = practiceAction(p);
  return (
    <section className={styles.start} aria-labelledby="start-title">
      <div>
        <h2 id="start-title" className={styles.cardTitle}>
          Your progress starts with your first lesson
        </h2>
        <p>Finish a lesson and your streak, your words and your skills show up here.</p>
      </div>
      <Link className="tk-btn tk-btn-primary" href={action.href}>
        {p.current_lesson ? `Start lesson · ${p.current_lesson.est_minutes} min` : action.label}
      </Link>
    </section>
  );
}

/** The month: none / practised / goal met / today. A real table: each day has its text. */
function Calendar({ progress: p, allLanguages }: { progress: Progress; allLanguages: boolean }) {
  const month = monthName(p.today);
  const weeks = calendarWeeks(p.calendar);
  const h = p.highlights;
  return (
    <section className={`tk-card ${styles.card}`} aria-labelledby="calendar-title">
      <div className={styles.cardHead}>
        <h2 id="calendar-title" className={styles.cardTitle}>
          {month}
        </h2>
        <p className={styles.muted}>Each square is one day</p>
      </div>
      <table className={styles.calendar}>
        <caption className="visually-hidden">
          Your practice in {month} {p.today.slice(0, 4)}
          {allLanguages ? ", all languages" : ""}
        </caption>
        <thead>
          <tr>
            {WEEKDAYS.map((d) => (
              <th key={d.long} scope="col">
                <span aria-hidden="true">{d.short}</span>
                <span className="visually-hidden">{d.long}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {weeks.map((week, i) => (
            <tr key={i}>
              {week.map((day, j) => (
                <td key={j}>
                  {day ? (
                    <span className={styles.day} data-state={dayState(day, p.today)} data-today={day.date === p.today || undefined} data-date={day.date}>
                      <span aria-hidden="true">{Number(day.date.slice(8))}</span>
                      <span className="visually-hidden">{dayLabel(day, p.today)}</span>
                    </span>
                  ) : null}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <ul className={styles.legend} aria-label="Key">
        <li>
          <span className={styles.swatch} data-state="none" aria-hidden="true" />
          No practice
        </li>
        <li>
          <span className={styles.swatch} data-state="practised" aria-hidden="true" />
          Practised
        </li>
        <li>
          <span className={styles.swatch} data-state="goal" aria-hidden="true" />
          Goal met
        </li>
        <li>
          <span className={styles.swatch} data-state="none" data-today aria-hidden="true" />
          Today
        </li>
      </ul>
      <p className={styles.note}>
        Goal: {h.daily_goal_min} minutes a day of lessons and reviews{allLanguages ? " in all your languages" : ""}. Met on{" "}
        {h.goal_days_this_month === 1 ? "1 day" : `${h.goal_days_this_month} days`} this month.
      </p>
    </section>
  );
}

/** Skill bars by exercise type, the weakest-skill tip and the week's XP. */
function Skills({ progress: p, languageName: name, allLanguages }: { progress: Progress; languageName: string; allLanguages: boolean }) {
  const tip = skillTip(p);
  const bars = weekBars(p.week, p.today);
  return (
    <section className={`tk-card ${styles.card}`} aria-labelledby="skills-title">
      <div className={styles.cardHead}>
        <h2 id="skills-title" className={styles.cardTitle}>
          Skills
        </h2>
        <p className={styles.muted}>From your answers in {name}</p>
      </div>
      <ul className={styles.skills}>
        {p.skills.map((s) => {
          const v = skillValue(s);
          return (
            <li key={s.id} className={styles.skill} data-skill={s.id} data-measured={s.score !== null || undefined}>
              <span className={styles.skillName}>
                {SKILL_COPY[s.id].name}
                <span className={styles.skillWhat}>{SKILL_COPY[s.id].what}</span>
              </span>
              <span className={`tk-bar ${styles.skillBar}`} aria-hidden="true">
                {s.score !== null ? <span className={styles.skillFill} style={{ width: percent(s.score) }} /> : null}
              </span>
              <span className={styles.skillValue}>
                <b>{v.value}</b>
                <span className={styles.skillWhat}>{v.detail}</span>
              </span>
            </li>
          );
        })}
        <li className={styles.skill} data-skill="speaking">
          <span className={styles.skillName}>
            Speaking
            <span className={styles.skillWhat}>Speak recordings stay on your device</span>
          </span>
          <span className={`tk-bar ${styles.skillBar}`} aria-hidden="true" />
          <span className={styles.skillValue}>
            <b>Not scored</b>
          </span>
        </li>
      </ul>
      {tip ? (
        <p className={styles.tip} data-weakest={p.weakest_skill}>
          <span>{tip.text}</span>{" "}
          <Link className={`tk-link ${styles.tipLink}`} href={tip.action.href}>
            {tip.action.label}
          </Link>
        </p>
      ) : null}

      <div className={styles.xp}>
        <div className={styles.cardHead}>
          <h3 id="xp-title" className={styles.subTitle}>
            XP this week
          </h3>
          <p className={styles.muted}>
            {p.highlights.xp_week} XP{allLanguages ? " · all languages" : ""}
          </p>
        </div>
        {p.highlights.xp_week > 0 ? (
          <ol className={styles.bars} aria-labelledby="xp-title">
            {bars.map((b) => (
              <li key={b.long} className={styles.barDay} data-today={b.today || undefined} data-future={b.future || undefined}>
                <span className={styles.barValue} aria-hidden="true">
                  {b.future || b.xp === 0 ? "" : b.xp}
                </span>
                <span className={styles.barTrack} aria-hidden="true">
                  {b.height > 0 ? <span className={styles.bar} style={{ height: `${b.height}%` }} /> : null}
                </span>
                <span className={styles.barLabel} aria-hidden="true">
                  {b.short}
                </span>
                <span className="visually-hidden">
                  {b.long}
                  {b.today ? " (today)" : ""}: {b.future ? "still to come" : `${b.xp} XP`}
                </span>
              </li>
            ))}
          </ol>
        ) : (
          <p className={styles.note}>No XP yet this week. Each lesson you finish earns some.</p>
        )}
      </div>
    </section>
  );
}

function Units({ progress: p, languageName: name }: { progress: Progress; languageName: string }) {
  return (
    <section className={`tk-card ${styles.card}`} aria-labelledby="units-title">
      <h2 id="units-title" className={styles.cardTitle}>
        Units
      </h2>
      {p.units.length === 0 ? (
        <p className={styles.note}>Lessons for {name} are on their way.</p>
      ) : (
        <ol className={styles.units}>
          {p.units.map((u, i) => {
            const share = u.lessons_total > 0 ? (u.lessons_done / u.lessons_total) * 100 : 0;
            return (
              <li key={u.id} className={styles.unit} data-state={u.state} aria-current={u.state === "current" ? "step" : undefined}>
                <h3 className={styles.unitTitle}>
                  Unit {i + 1} · {u.title}
                </h3>
                <span className={styles.unitBar} aria-hidden="true">
                  {share > 0 ? <span style={{ width: `${share}%` }} /> : null}
                </span>
                <p className={styles.unitNote}>{unitNote(u, i)}</p>
                {u.state === "current" && p.current_lesson && p.current_lesson.unit_id === u.id ? (
                  <Link className={styles.unitLink} href={`/lesson/${encodeURIComponent(p.current_lesson.id)}`}>
                    Continue: {p.current_lesson.title}
                  </Link>
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

const SORTS: Array<{ sort: WordSort; label: string; caption: string }> = [
  { sort: "word", label: "Word", caption: "A to Z" },
  { sort: "strength", label: "Memory strength", caption: "weakest first" },
  { sort: "due", label: "Next review", caption: "soonest review first" },
];

function SortHeader({ lang, sort, current, label, all }: { lang: string; sort: WordSort; current: WordSort; label: string; all: boolean }) {
  const extra: Record<string, string> = sort === "strength" ? {} : { sort };
  if (all) extra.words = "all";
  return (
    <th scope="col" aria-sort={sort === current ? "ascending" : undefined}>
      <Link className={styles.sortLink} href={`${progressHref(lang, extra)}#words`}>
        {label}
        {sort === current ? (
          <span className={styles.sortArrow} aria-hidden="true">
            ↑
          </span>
        ) : null}
      </Link>
    </th>
  );
}

/** The words table: FSRS strength and next review, weakest first; sorting and paging are links. */
function Words({ progress: p, languageName: name, lang, sort, all }: { progress: Progress; languageName: string; lang?: string; sort: WordSort; all: boolean }) {
  const words = sortWords(p.words, sort);
  const shown = all ? words : words.slice(0, WORDS_PAGE);
  const caption = SORTS.find((s) => s.sort === sort)!.caption;
  const head = (s: WordSort) => <SortHeader lang={p.lang} sort={s} current={sort} label={SORTS.find((x) => x.sort === s)!.label} all={all} />;
  return (
    <section id="words" className={`tk-card ${styles.card}`} aria-labelledby="words-title">
      <div className={styles.cardHead}>
        <h2 id="words-title" className={styles.cardTitle}>
          Your words
        </h2>
        <p className={styles.muted}>Memory strength = chance you&apos;d recall it today</p>
      </div>
      {p.words.length === 0 ? (
        <p className={styles.note}>Words you learn in {name} show up here, weakest first, with when each one comes back for review.</p>
      ) : (
        <>
          <table className={`tk-table ${styles.words}`}>
            <caption className="visually-hidden">
              Your {name} words, {caption}: {shown.length} of {p.words_total}
            </caption>
            <thead>
              <tr>
                {head("word")}
                <th scope="col" className={styles.colMeaning}>
                  Meaning
                </th>
                {head("strength")}
                {head("due")}
              </tr>
            </thead>
            <tbody>
              {shown.map((w) => {
                // Learning / relearning words read by their state, as on the review hub.
                const tone = w.state === "review" ? STRENGTH_TONE[w.strength] : LEARNING_TONE;
                const label = w.state === "review" ? STRENGTH_LABEL[w.strength] : STATE_LABEL[w.state];
                return (
                  <tr key={w.lexeme.id} data-lexeme={w.lexeme.id}>
                    <td>
                      <Link className={styles.wordLink} href={`/lexicon/${encodeURIComponent(w.lexeme.id)}`} lang={lang}>
                        {w.lexeme.text}
                      </Link>
                      <span className={styles.glossInline}>{w.lexeme.gloss_en}</span>
                    </td>
                    <td className={styles.colMeaning}>{w.lexeme.gloss_en}</td>
                    <td>
                      <span className={styles.strengthCell}>
                        <span className={`tk-bar ${styles.strengthBar}`} aria-hidden="true">
                          <span className={styles.fill} data-tone={tone} style={{ width: percent(w.retrievability) }} />
                        </span>
                        <span className={styles.strength} data-tone={tone}>
                          {label}
                          <span className="visually-hidden">, {percent(w.retrievability)} chance you&apos;d recall it</span>
                        </span>
                      </span>
                    </td>
                    <td className={styles.next}>{nextReview(w.due, p.now, p.today, p.timezone)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {p.words_total > p.words.length ? (
            <p className={styles.note}>
              Showing the {p.words.length} weakest of your {p.words_total} words.
            </p>
          ) : null}
          <div className={styles.wordsFoot}>
            {!all && words.length > shown.length ? (
              <Link className={`tk-btn ${styles.footBtn}`} href={`${progressHref(p.lang, { ...(sort === "strength" ? {} : { sort }), words: "all" })}#words`}>
                Show all {words.length} words
              </Link>
            ) : null}
            {p.reviews_due > 0 ? (
              <Link className={`tk-link ${styles.footLink}`} href={reviewHref(p.lang)}>
                Review {p.reviews_due === 1 ? "the word that's due" : `the ${p.reviews_due} words that are due`} →
              </Link>
            ) : null}
          </div>
        </>
      )}
    </section>
  );
}

/** Switch the page's language between enrolled ones (a `<details>` disclosure: no JS needed). */
function LanguageSwitcher({ current, enrolled }: { current: string; enrolled: string[] }) {
  const languages = enrolled.includes(current) ? enrolled : [current, ...enrolled];
  return (
    <details className={styles.switcher}>
      <summary className="tk-lang" style={langColorStyle(current)}>
        <i aria-hidden="true" />
        <span className="visually-hidden">Switch language, current: </span>
        {languageName(current)}
        <Icon name="chevron-down" />
      </summary>
      <div className={`tk-card ${styles.switcherPanel}`}>
        <ul aria-label="Your languages">
          {languages.map((code) => (
            <li key={code}>
              <a className="tk-lang" style={langColorStyle(code)} href={progressHref(code)} aria-current={code === current ? "page" : undefined}>
                <i aria-hidden="true" />
                {languageName(code)}
              </a>
            </li>
          ))}
        </ul>
        <Link className="tk-link" href="/start">
          Add a language
        </Link>
      </div>
    </details>
  );
}
