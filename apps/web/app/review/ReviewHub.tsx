import { Sidebar, TabBar } from "@tamka/ui";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import { appNav } from "@/lib/learn/nav";
import { langTag, languageName } from "@/lib/lesson/language";
import { STRENGTH_LABEL, STRENGTH_TONE, dueWords, estimateMinutes, hubState, percent, wordCount } from "@/lib/review/summary";
import type { LexemeMemory, ReviewSummary } from "@/lib/review/types";
import { Notes } from "@/components/trust/Notes";
import type { Notification } from "@/lib/trust/types";
import { ModeStart } from "./ModeStart";
import { WhyNow } from "./WhyNow";
import styles from "./review.module.css";

export interface ReviewHubProps {
  lang: string;
  summary: ReviewSummary;
  /** The "Why now?" chart for the weakest due word (or the weakest word). */
  memory: LexemeMemory | null;
  /** ISO time of this render. */
  now: string;
  timeZone?: string;
  /** Resolved reports the learner hasn't seen (M5-04 in-app notes). */
  notifications?: Notification[];
}

/** Due words shown in the list before "+ N more" (ReviewHub artboard). */
const LIST_MAX = 5;

/**
 * Review hub (design/SCREENS.md → Review hub, M4-03). Server-rendered; only the mode toggle and the
 * chart's word picker hydrate. Counts are the API's (GET /reviews/summary).
 */
export function ReviewHub({ lang, summary, memory, now, timeZone, notifications = [] }: ReviewHubProps) {
  const name = languageName(lang);
  const tag = langTag(lang);
  const nav = appNav("review", summary.due_now, lang);
  const state = hubState(summary);
  const due = dueWords(summary, new Date(now));
  const shown = due.slice(0, LIST_MAX);
  const more = Math.max(0, summary.due_now - shown.length);

  return (
    <div className={styles.layout}>
      <header className={styles.sidebar}>
        <Logo size="sm" />
        <Sidebar items={nav.sidebar} label="App" />
      </header>

      <main className={styles.main}>
        <Notes notifications={notifications} />
        <section className={styles.hero} data-state={state} aria-labelledby="hub-title">
          <div className={styles.heroText}>
            <p className={styles.eyebrow}>Review · {name}</p>
            {state === "due" ? (
              <>
                <h1 id="hub-title" className={styles.heroTitle}>
                  {wordCount(summary.due_now)} {summary.due_now === 1 ? "is" : "are"} fading
                </h1>
                <p className={styles.heroSub}>A {estimateMinutes(summary.due_now)}-minute review now keeps them from slipping away.</p>
              </>
            ) : state === "clear" ? (
              <>
                <h1 id="hub-title" className={styles.heroTitle}>
                  Nothing to review right now
                </h1>
                <p className={styles.heroSub}>Your words are holding up. They&apos;ll come back here just before they fade.</p>
              </>
            ) : (
              <>
                <h1 id="hub-title" className={styles.heroTitle}>
                  Nothing to review yet
                </h1>
                <p className={styles.heroSub}>Finish a lesson and its words show up here, just before you&apos;d forget them.</p>
              </>
            )}
          </div>
          {state === "due" ? (
            <ModeStart lang={lang} minutes={estimateMinutes(summary.due_now)} />
          ) : (
            <Link className={`tk-btn ${styles.startBtn}`} href={`/learn?lang=${encodeURIComponent(lang)}`}>
              {state === "empty" ? "Start a lesson" : "Back to your path"}
            </Link>
          )}
        </section>

        {state !== "empty" ? (
          <div className={styles.grid}>
            <WhyNow words={summary.words} initial={memory} now={now} timeZone={timeZone} lang={tag} />

            <section className={`tk-card ${styles.panel}`} aria-labelledby="due-title">
              <div className={styles.panelHead}>
                <h2 id="due-title" className={styles.panelTitle}>
                  Due now
                </h2>
                {shown.length > 1 ? <span className={styles.muted}>Weakest first</span> : null}
              </div>
              {shown.length > 0 ? (
                <ul className={styles.words} aria-label="Words due now">
                  {shown.map((w) => (
                    <li key={w.lexeme.id} className={styles.word} data-strength={w.strength}>
                      <span className={styles.term} lang={tag}>
                        {w.lexeme.text}
                      </span>
                      <span className={styles.gloss}>{w.lexeme.gloss_en}</span>
                      <span className="tk-bar" aria-hidden="true">
                        <span className={styles.fill} data-tone={STRENGTH_TONE[w.strength]} style={{ width: percent(w.retrievability) }} />
                      </span>
                      <span className={styles.strength} data-tone={STRENGTH_TONE[w.strength]}>
                        {STRENGTH_LABEL[w.strength]}
                        <span className="visually-hidden">, {percent(w.retrievability)} chance you&apos;d recall it</span>
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className={styles.muted}>Nothing is due. Nice and steady.</p>
              )}
              {more > 0 ? <p className={styles.muted}>+ {more} more</p> : null}
              <dl className={styles.tiles}>
                <div className={styles.tile}>
                  <dt>Tomorrow</dt>
                  <dd>{wordCount(summary.due_tomorrow)}</dd>
                </div>
                <div className={styles.tile}>
                  <dt>This week</dt>
                  <dd>{wordCount(summary.due_week)}</dd>
                </div>
              </dl>
            </section>
          </div>
        ) : null}
      </main>

      <div className={styles.tabbar}>
        <TabBar items={nav.tabs} label="Tabs" />
      </div>
    </div>
  );
}
