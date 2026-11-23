import { Icon, PathNode, Sidebar, Stat, TabBar } from "@tamka/ui";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import { langColorStyle } from "@/lib/languages";
import { LIVE_ROUTES, appNav } from "@/lib/learn/nav";
import type { ReactNode } from "react";
import { dailyGoal, flattenPath, guidebookHref, lockedReason, lockedUnitReason, streakMessage, visibleUnits, type DailyGoal } from "@/lib/learn/path";
import type { CoursePath, Me, PathUnit } from "@/lib/learn/types";
import { languageName } from "@/lib/lesson/language";
import { reviewHref } from "@/lib/review/api";
import { Notes } from "@/components/trust/Notes";
import { SignOut } from "@/components/SignOut";
import type { Notification } from "@/lib/trust/types";
import { LockedNode } from "./LockedNode";
import styles from "./learn.module.css";

export interface LearnViewProps {
  me: Pick<Me, "kind" | "enrolments" | "email">;
  lang: string;
  path: CoursePath;
  /** Resolved reports the learner hasn't seen (M5-04 in-app notes). */
  notifications?: Notification[];
}

/**
 * Home and path (design/SCREENS.md → Learn — home & path, Mobile home). One responsive layout:
 * Sidebar + right rail from 768 px, a tab bar below. Server-rendered; only locked nodes hydrate.
 */
export function LearnView({ me, lang, path, notifications = [] }: LearnViewProps) {
  const name = languageName(lang);
  const { stats } = path;
  const nav = appNav("learn", stats.reviews_due, lang);
  const nodes = flattenPath(path);
  const goal = streakMessage(stats);
  const ring = dailyGoal(stats);
  const anyDone = nodes.some((n) => n.lesson.state === "done");
  const { units, preview } = visibleUnits(path);

  return (
    <div className={styles.layout}>
      <header className={styles.sidebar}>
        <Logo size="sm" />
        <Sidebar items={nav.sidebar} label="App" />
      </header>

      <aside className={styles.status} aria-label="Language and stats">
        <LanguageSwitcher current={lang} enrolled={me.enrolments.map((e) => e.lang)} />
        <div className={styles.stats}>
          <Stat kind="streak" value={stats.streak_days} />
          <span>
            <Stat kind="xp" value={stats.xp_week} />
            <span className="visually-hidden"> this week</span>
          </span>
        </div>
      </aside>

      <main id="main" className={styles.path}>
        <h1 className="visually-hidden">Your {name} path</h1>
        <Notes notifications={notifications} />
        {units.map((unit, u) => {
          const unitNodes = nodes.filter((n) => n.unit.id === unit.id);
          const headingId = `unit-${u}`;
          return (
            <section key={unit.id} className={styles.unit} aria-labelledby={headingId}>
              <div className={styles.banner} style={langColorStyle(lang)}>
                <UnitHeading unit={unit} kicker={`${name} · Unit ${u + 1}`} headingId={headingId} />
              </div>
              <ol className={styles.nodes} aria-label={`${unit.title} lessons`}>
                {unitNodes.map(({ lesson, number, previous, offset }) => {
                  const href = `/lesson/${encodeURIComponent(lesson.id)}`;
                  if (lesson.state === "locked") {
                    return <LockedNode key={lesson.id} title={lesson.title} reason={lockedReason(previous)} offset={offset} />;
                  }
                  return (
                    <PathNode
                      key={lesson.id}
                      as="li"
                      title={lesson.title}
                      status={lesson.state}
                      href={href}
                      offset={offset}
                      bubble={lesson.state === "current" ? `Lesson ${number} · ${lesson.est_minutes} min` : undefined}
                    />
                  );
                })}
              </ol>
            </section>
          );
        })}
        {preview ? (
          <section className={styles.unit} aria-labelledby="unit-next" data-state="locked">
            <div className={`${styles.banner} ${styles.lockedBanner}`}>
              <UnitHeading unit={preview.unit} kicker={`${name} · Unit ${units.length + 1}`} headingId="unit-next">
                <p className={styles.lockNote}>
                  <Icon name="lock" />
                  <span>
                    <b>Locked.</b> {lockedUnitReason(preview.previous, preview.unit.lessons.length)}
                  </span>
                </p>
              </UnitHeading>
            </div>
          </section>
        ) : null}
        {path.units.length === 0 ? <p className={styles.empty}>Lessons for {name} are on their way.</p> : null}
      </main>

      <aside className={styles.cards} aria-label="Today">
        <section className={`tk-card ${styles.card}`} aria-labelledby="goal-title" data-tone={goal.tone}>
          <div className={styles.cardHead}>
            <span className={styles.cardIcon} data-tone={goal.tone === "success" ? "leaf" : "amber"} aria-hidden="true">
              <Icon name={goal.tone === "success" ? "success" : "flame"} />
            </span>
            <h2 id="goal-title" className={styles.cardTitle}>
              {goal.title}
            </h2>
          </div>
          <p className={styles.cardText}>{goal.text}</p>
        </section>

        <section className={`tk-card ${styles.card}`} aria-labelledby="minutes-title">
          <div className={styles.cardHead}>
            <GoalRing goal={ring} />
            <div>
              <h2 id="minutes-title" className={styles.cardTitle}>
                {ring.title}
              </h2>
              <p className={styles.cardText}>{ring.text}</p>
            </div>
          </div>
        </section>

        <section className={`tk-card ${styles.card}`} aria-labelledby="reviews-title">
          <div className={styles.cardHead}>
            <span className={styles.cardIcon} data-tone="amber" aria-hidden="true">
              <Icon name="clock" />
            </span>
            <h2 id="reviews-title" className={styles.cardTitle}>
              {stats.reviews_due > 0 ? `${stats.reviews_due} ${stats.reviews_due === 1 ? "word" : "words"} to review` : "No reviews due"}
            </h2>
          </div>
          {stats.reviews_due > 0 ? (
            LIVE_ROUTES.review ? (
              <>
                <p className={styles.cardText}>Review them now and they&apos;ll stick for weeks.</p>
                <Link className="tk-btn tk-btn-block" href={reviewHref(lang)}>
                  Review now
                </Link>
              </>
            ) : (
              <p className={styles.cardText}>Review sessions open soon. Your memory model is already tracking them.</p>
            )
          ) : (
            <p className={styles.cardText}>Words you learn come back here just before you&apos;d forget them.</p>
          )}
        </section>

        {me.kind === "guest" && anyDone ? (
          <section className={`tk-card ${styles.card}`} aria-labelledby="save-title">
            <h2 id="save-title" className={styles.cardTitle}>
              Save your progress
            </h2>
            <p className={styles.cardText}>Keep your streak on any device. All it takes is your email.</p>
            <Link className="tk-btn tk-btn-block" href="/save">
              Save progress
            </Link>
          </section>
        ) : null}

        {me.kind === "user" ? (
          <section className={`tk-card ${styles.card}`} aria-labelledby="account-title">
            <h2 id="account-title" className={styles.cardTitle}>
              Account
            </h2>
            {me.email ? <p className={styles.cardText}>Signed in as {me.email}</p> : null}
            <SignOut />
          </section>
        ) : null}
      </aside>

      <div className={styles.tabbar}>
        <TabBar items={nav.tabs} label="Tabs" />
      </div>
    </div>
  );
}

/**
 * Today's minutes against the daily goal (owner decision 2026-11-23: separate from the streak).
 * One image with a text equivalent ("6 of 10 minutes today"); the arc is decorative inside it.
 */
function GoalRing({ goal }: { goal: DailyGoal }) {
  const r = 22;
  const c = 2 * Math.PI * r;
  const filled = (goal.value / goal.max) * c;
  return (
    <div className={styles.ring} role="img" aria-label={goal.label} data-met={goal.met || undefined}>
      <svg viewBox="0 0 56 56" width="56" height="56" aria-hidden="true" focusable="false">
        <circle className={styles.ringTrack} cx="28" cy="28" r={r} />
        {filled > 0 ? <circle className={styles.ringFill} cx="28" cy="28" r={r} strokeDasharray={`${filled} ${c}`} transform="rotate(-90 28 28)" /> : null}
      </svg>
      <span className={styles.ringValue} aria-hidden="true">
        {goal.value}
      </span>
    </div>
  );
}

/** Kicker, title and subtitle of a unit banner, plus its Guidebook link when the unit has one. */
function UnitHeading({ unit, kicker, headingId, children }: { unit: PathUnit; kicker: string; headingId: string; children?: ReactNode }) {
  return (
    <>
      <div className={styles.bannerText}>
        <p className={styles.kicker}>{kicker}</p>
        <h2 id={headingId} className={styles.unitTitle}>
          {unit.title}
        </h2>
        {unit.subtitle ? <p className={styles.unitSub}>{unit.subtitle}</p> : null}
        {children}
      </div>
      {unit.has_guidebook ? (
        // aria-label, not a visually-hidden suffix: Chromium spaces it ("Guidebook : …"), and the
        // label still contains the visible "Guidebook" (WCAG 2.5.3).
        <Link className={styles.guideLink} href={guidebookHref(unit.id)} aria-label={`Guidebook: ${unit.title}`}>
          <Icon name="book" />
          Guidebook
        </Link>
      ) : null}
    </>
  );
}

/** Switch between enrolled languages, or add one. A `<details>` disclosure: works without JS. */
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
              <a className="tk-lang" style={langColorStyle(code)} href={`/learn?lang=${encodeURIComponent(code)}`} aria-current={code === current ? "page" : undefined}>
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
