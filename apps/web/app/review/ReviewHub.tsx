import { Sidebar, TabBar } from "@tamka/ui";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import { appNav } from "@/lib/learn/nav";
import { langTag, languageName } from "@/lib/lesson/language";
import {
  LEARNING_TONE,
  STATE_LABEL,
  STRENGTH_LABEL,
  STRENGTH_TONE,
  dueCopy,
  dueGroups,
  estimateMinutes,
  hubState,
  percent,
  wordCount,
} from "@/lib/review/summary";
import type { LexemeMemory, ReviewMode, ReviewSummary, WordMemory } from "@/lib/review/types";
import { Notes } from "@/components/trust/Notes";
import type { Notification } from "@/lib/trust/types";
import { ModeStart } from "./ModeStart";
import { WhyNow } from "./WhyNow";
import styles from "./review.module.css";

export interface ReviewHubProps {
  lang: string;
  summary: ReviewSummary;
  /** The "Why now?" chart for the weakest fading word (else the weakest due word, else the weakest word). */
  memory: LexemeMemory | null;
  /** ISO time of this render. */
  now: string;
  timeZone?: string;
  /** Resolved reports the learner hasn't seen (M5-04 in-app notes). */
  notifications?: Notification[];
  /** The review type selected at first (`?mode=`); Mixed by default. */
  mode?: ReviewMode;
}

/** Due words shown per group before "+ N more" (ReviewHub artboard). */
const LIST_MAX = 5;

/**
 * Review hub (design/SCREENS.md → Review hub, M4-03). Server-rendered; only the mode toggle and the
 * chart's word picker hydrate. Counts are the API's (GET /reviews/summary). Due words come in two
 * groups: fading (FSRS review state, recall has dropped to the target) and still learning
 * (learning / relearning state: short steps, not forgetting).
 */
export function ReviewHub({ lang, summary, memory, now, timeZone, notifications = [], mode = "mixed" }: ReviewHubProps) {
  const name = languageName(lang);
  const tag = langTag(lang);
  const nav = appNav("review", summary.due_now, lang);
  const state = hubState(summary);
  const groups = dueGroups(summary, new Date(now));
  const copy = state === "due" ? dueCopy(summary) : null;

  return (
    <div className={styles.layout}>
      <header className={styles.sidebar}>
        <Logo size="sm" />
        <Sidebar items={nav.sidebar} label="App" />
      </header>

      <main id="main" className={styles.main}>
        <Notes notifications={notifications} />
        <section className={styles.hero} data-state={copy?.tone ?? state} aria-labelledby="hub-title">
          <div className={styles.heroText}>
            <p className={styles.eyebrow}>Review · {name}</p>
            {copy ? (
              <>
                <h1 id="hub-title" className={styles.heroTitle}>
                  {copy.title}
                </h1>
                <p className={styles.breakdown}>{copy.breakdown}</p>
                <p className={styles.heroSub}>{copy.sub}</p>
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
            <ModeStart lang={lang} minutes={estimateMinutes(summary.due_now)} initial={mode} />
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
              </div>
              {groups.fading.length > 0 ? (
                <DueGroup id="due-fading" title="Fading" note="Weakest first" words={groups.fading} total={summary.due_fading} more="more fading" lang={tag} />
              ) : null}
              {groups.learning.length > 0 ? (
                <DueGroup
                  id="due-learning"
                  title="Still learning"
                  note="Practise again"
                  words={groups.learning}
                  total={summary.due_learning}
                  more="more still learning"
                  lang={tag}
                />
              ) : null}
              {groups.fading.length + groups.learning.length === 0 ? <p className={styles.muted}>Nothing is due. Nice and steady.</p> : null}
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

interface DueGroupProps {
  id: string;
  title: string;
  note: string;
  words: WordMemory[];
  /** The API's count for this group (the list shows at most LIST_MAX). */
  total: number;
  more: string;
  lang?: string;
}

/** One group of due words with strength bars: fading words by strength band, learning ones by state. */
function DueGroup({ id, title, note, words, total, more, lang }: DueGroupProps) {
  const shown = words.slice(0, LIST_MAX);
  const extra = Math.max(0, total - shown.length);
  return (
    <div className={styles.group}>
      <div className={styles.panelHead}>
        <h3 id={id} className={styles.groupTitle}>
          {title} <span className={styles.groupCount}>({total})</span>
        </h3>
        {shown.length > 1 ? <span className={styles.muted}>{note}</span> : null}
      </div>
      <ul className={styles.words} aria-labelledby={id}>
        {shown.map((w) => {
          const tone = w.state === "review" ? STRENGTH_TONE[w.strength] : LEARNING_TONE;
          const label = w.state === "review" ? STRENGTH_LABEL[w.strength] : STATE_LABEL[w.state];
          return (
            <li key={w.lexeme.id} className={styles.word} data-strength={w.strength} data-state={w.state}>
              <span className={styles.term} lang={lang}>
                {w.lexeme.text}
              </span>
              <span className={styles.gloss}>{w.lexeme.gloss_en}</span>
              <span className="tk-bar" aria-hidden="true">
                <span className={styles.fill} data-tone={tone} style={{ width: percent(w.retrievability) }} />
              </span>
              <span className={styles.strength} data-tone={tone}>
                {label}
                <span className="visually-hidden">, {percent(w.retrievability)} chance you&apos;d recall it</span>
              </span>
            </li>
          );
        })}
      </ul>
      {extra > 0 ? (
        <p className={styles.muted}>
          + {extra} {more}
        </p>
      ) : null}
    </div>
  );
}
