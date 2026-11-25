import { Icon, PathNode, Sidebar, Stat, TabBar, TrustBadge } from "@tamka/ui";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import { PlayButton } from "@/components/audio/PlayButton";
import { langColorStyle, langFillStyle, langTagFor } from "@/lib/languages";
import { LIVE_ROUTES, appNav } from "@/lib/learn/nav";
import type { ReactNode } from "react";
import {
  dailyGoal,
  flattenPath,
  guidebookHref,
  isNewLearner,
  lockedReason,
  lockedUnitReason,
  startHere,
  streakMessage,
  unitProgress,
  visibleUnits,
  type DailyGoal,
  type PathNodeView,
} from "@/lib/learn/path";
import { reasonLine } from "@/lib/learn/reason";
import type { CoursePath, KeyPhrase, Me, PathUnit, PhraseOfTheDay } from "@/lib/learn/types";
import { languageName } from "@/lib/lesson/language";
import { REVIEW_SIGNUP_LANGS, helpReviewCopy, reviewerJoinHref } from "@/lib/reviewers";
import { progressHref } from "@/lib/progress/view";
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
  /** GET /v1/courses/{lang}/phrase-of-the-day (design pass item 8); null if unavailable. */
  phrase?: PhraseOfTheDay | null;
}

/**
 * Home and path (design/SCREENS.md → Learn — home & path, Mobile home). One responsive layout:
 * Sidebar + right rail from 768 px, a tab bar below. Server-rendered; locked nodes and the play
 * buttons hydrate. A brand-new learner gets one "Start here" card instead of empty stats cards;
 * the streak, goal and review cards appear once they have something to say (design pass).
 */
export function LearnView({ me, lang, path, notifications = [], phrase = null }: LearnViewProps) {
  const name = languageName(lang);
  const tag = langTagFor(lang);
  const { stats } = path;
  const nav = appNav("learn", stats.reviews_due, lang);
  const nodes = flattenPath(path);
  const goal = streakMessage(stats);
  const ring = dailyGoal(stats);
  const fresh = isNewLearner(path);
  const start = fresh ? startHere(path) : null;
  const { units, preview } = visibleUnits(path);
  // Why they're learning this course (M8-03b): one line of copy, nothing else changes.
  const why = reasonLine(me.enrolments.find((e) => e.lang === lang)?.goal, name);
  // A brand-new learner's first phrase and the phrase of the day can coincide: show it once.
  const daily = phrase && !(start?.phrase && start.phrase.id === phrase.phrase.id) ? phrase : null;

  const renderNodes = (unit: PathUnit) => {
    const unitNodes = nodes.filter((n) => n.unit.id === unit.id);
    return (
      <ol className={styles.nodes} aria-label={`${unit.title} lessons`}>
        {unitNodes.map((view, i) => (
          <Node key={view.lesson.id} view={view} nextOffset={unitNodes[i + 1]?.offset} lang={tag} />
        ))}
      </ol>
    );
  };

  return (
    <div className={styles.layout} data-new={fresh || undefined}>
      <header className={styles.sidebar}>
        <Logo size="sm" />
        <Sidebar items={nav.sidebar} label="App" />
      </header>

      <aside className={styles.status} aria-label="Language and stats">
        <LanguageSwitcher current={lang} enrolled={me.enrolments.map((e) => e.lang)} />
        {/* The way to /progress on phones, where the tab bar has no Progress tab (M8-02). */}
        <Link className={styles.stats} href={progressHref(lang)}>
          <span className="visually-hidden">Your progress: </span>
          <Stat kind="streak" value={stats.streak_days} />
          <span>
            <Stat kind="xp" value={stats.xp_week} />
            <span className="visually-hidden"> this week</span>
          </span>
        </Link>
      </aside>

      <main id="main" className={styles.path}>
        <h1 className="visually-hidden">Your {name} path</h1>
        <Notes notifications={notifications} />
        {units.map((unit, u) => {
          const headingId = `unit-${u}`;
          return (
            <section key={unit.id} className={styles.unit} aria-labelledby={headingId}>
              <div className={styles.banner} style={langFillStyle(lang)}>
                <UnitHeading unit={unit} kicker={`${name} · Unit ${u + 1}`} headingId={headingId} />
              </div>
              {renderNodes(unit)}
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
            {renderNodes(preview.unit)}
          </section>
        ) : null}
        {path.units.length === 0 ? <p className={styles.empty}>Lessons for {name} are on their way.</p> : null}
      </main>

      <aside className={styles.cards} aria-label="Today">
        {why ? (
          <p className={styles.reason} data-reason="">
            {why}{" "}
            <Link className="tk-link" href="/settings#learning" aria-label="Change why you're learning">
              Change
            </Link>
          </p>
        ) : null}
        {start ? (
          <section className={`tk-card ${styles.card} ${styles.startCard}`} aria-labelledby="start-title">
            <p className={styles.cardKicker}>
              Lesson 1 · {start.lesson.title}
            </p>
            <h2 id="start-title" className={styles.cardTitle}>
              Start here
            </h2>
            {start.phrase ? <PhraseRow phrase={start.phrase} lang={tag} /> : null}
            <Link className="tk-btn tk-btn-primary tk-btn-block" href={`/lesson/${encodeURIComponent(start.lesson.id)}`}>
              Start lesson · {start.lesson.est_minutes} min
            </Link>
          </section>
        ) : null}

        {daily ? (
          <section className={`tk-card ${styles.card}`} aria-labelledby="phrase-title" data-phrase-of-the-day={daily.date}>
            <div className={styles.cardHead}>
              <span className={styles.cardIcon} data-tone="voice" aria-hidden="true">
                <Icon name="sparkle" />
              </span>
              <h2 id="phrase-title" className={styles.cardTitle}>
                Phrase of the day
              </h2>
            </div>
            <PhraseRow phrase={daily.phrase} lang={tag} />
            <div className={styles.cardFoot}>
              <TrustBadge status={daily.phrase.trust} />
              {/* aria-label, not a visually-hidden suffix: Chromium spaces it ("Word page : …"). */}
              <Link className="tk-link" href={`/lexicon/${encodeURIComponent(daily.phrase.id)}`} aria-label={`Word page: ${daily.phrase.text}`}>
                Word page
              </Link>
            </div>
          </section>
        ) : null}

        {!fresh ? (
          <>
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
          </>
        ) : null}

        {me.kind === "guest" && !fresh ? (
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

        {!fresh && REVIEW_SIGNUP_LANGS.includes(lang) ? (
          <section className={`tk-card ${styles.card}`} aria-labelledby="help-review-title" data-help-review={lang}>
            <h2 id="help-review-title" className={styles.cardTitle}>
              Help check {name}
            </h2>
            <p className={styles.cardText}>Native speakers check every lesson before learners see it. Fluent speakers are welcome too.</p>
            <Link className={`tk-link ${styles.cardLink}`} href={reviewerJoinHref(lang)}>
              {helpReviewCopy(name)}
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

/** One lesson on the path, with its key phrase under the title and a line to the next node. */
function Node({ view, nextOffset, lang }: { view: PathNodeView; nextOffset?: number; lang?: string }) {
  const { lesson, number, previous, offset } = view;
  const detail = lesson.key_phrase ? <span lang={lang}>{lesson.key_phrase.text}</span> : undefined;
  if (lesson.state === "locked") {
    return <LockedNode title={lesson.title} reason={lockedReason(previous)} offset={offset} nextOffset={nextOffset} detail={detail} />;
  }
  return (
    <PathNode
      as="li"
      title={lesson.title}
      status={lesson.state}
      href={`/lesson/${encodeURIComponent(lesson.id)}`}
      offset={offset}
      nextOffset={nextOffset}
      detail={detail}
      bubble={lesson.state === "current" ? `Lesson ${number} · ${lesson.est_minutes} min` : undefined}
    />
  );
}

/** A phrase with its clip (or "No audio yet") and its meaning. */
function PhraseRow({ phrase, lang }: { phrase: KeyPhrase; lang?: string }) {
  return (
    <div className={styles.phraseRow}>
      <PlayButton url={phrase.audio_url} text={phrase.text} source={phrase.audio_source ?? undefined} />
      <div>
        <p className={styles.phrase} lang={lang}>
          {phrase.text}
        </p>
        <p className={styles.cardText}>{phrase.gloss_en}</p>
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

/** Kicker, title, subtitle and progress of a unit banner, plus its Guidebook link when it has one. */
function UnitHeading({ unit, kicker, headingId, children }: { unit: PathUnit; kicker: string; headingId: string; children?: ReactNode }) {
  const progress = unitProgress(unit);
  return (
    <>
      <div className={styles.bannerText}>
        <p className={styles.kicker}>{kicker}</p>
        <h2 id={headingId} className={styles.unitTitle}>
          {unit.title}
        </h2>
        {unit.subtitle ? <p className={styles.unitSub}>{unit.subtitle}</p> : null}
        <div className={styles.unitProgress}>
          <span className={styles.unitBar} aria-hidden="true">
            <span style={{ width: `${progress.total ? (progress.done / progress.total) * 100 : 0}%` }} />
          </span>
          <span>{progress.text}</span>
        </div>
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
