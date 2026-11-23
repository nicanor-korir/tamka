"use client";

import Link from "next/link";
import { useSyncExternalStore } from "react";
import { langTag, praiseFor } from "@/lib/lesson/language";
import { formatDuration, formatNextReview, parseResult, readResultRaw } from "@/lib/lesson/result";
import styles from "./done.module.css";

const noop = () => () => undefined;

/**
 * Lesson complete (design/SCREENS.md → Lesson complete). XP, accuracy and time come from the API.
 * Guests also get the skippable "Save your progress" prompt (PRD journey 1).
 */
export function LessonDone({ lessonId, now, isGuest = false }: { lessonId: string; now?: Date; isGuest?: boolean }) {
  // sessionStorage is client-only; the server render shows the loading line.
  const raw = useSyncExternalStore(noop, () => readResultRaw(lessonId), () => undefined);
  const stored = raw === undefined ? undefined : parseResult(raw, lessonId);

  if (stored === undefined) {
    return (
      <main id="main" className={styles.page}>
        <p role="status">Loading your results…</p>
      </main>
    );
  }

  const lessonHref = `/lesson/${encodeURIComponent(lessonId)}`;
  if (stored === null) {
    return (
      <main id="main" className={styles.page}>
        <div className={styles.content}>
          <h1 className={styles.title}>No results to show</h1>
          <p className={styles.sub}>Results only stay open in the tab where you finished the lesson.</p>
        </div>
        <div className={styles.actions}>
          <Link className="tk-btn tk-btn-primary tk-btn-block" href={lessonHref}>
            Play this lesson
          </Link>
          <Link className="tk-btn tk-btn-block" href="/learn">
            Back to your path
          </Link>
        </div>
      </main>
    );
  }

  const { result, lang, title } = stored;
  const tag = langTag(lang);
  const praise = praiseFor(lang);
  const today = now ?? new Date();

  return (
    <main id="main" className={styles.page}>
      <div className={styles.content}>
        <span className={styles.logo} aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
        {praise ? (
          <>
            <h1 className={styles.title} lang={tag}>
              {praise.text}
            </h1>
            <p className={styles.sub}>Lesson complete: {title}</p>
          </>
        ) : (
          <>
            <h1 className={styles.title}>Lesson complete</h1>
            <p className={styles.sub}>{title}</p>
          </>
        )}

        <dl className={styles.tiles}>
          <div className={styles.tile}>
            <dt>XP</dt>
            <dd className={styles.xp}>+{result.xp}</dd>
          </div>
          <div className={styles.tile}>
            <dt>Accuracy</dt>
            <dd className={styles.accuracy}>{Math.round(result.accuracy * 100)}%</dd>
          </div>
          <div className={styles.tile}>
            <dt>Time</dt>
            <dd>{formatDuration(result.duration_ms)}</dd>
          </div>
        </dl>

        {result.new_words.length > 0 ? (
          <section className={styles.words} aria-labelledby="new-words">
            <h2 id="new-words">New words · next review</h2>
            <ul>
              {result.new_words.map(({ lexeme, next_review_at }) => {
                const when = next_review_at ? formatNextReview(next_review_at, today) : "";
                return (
                  <li key={lexeme.id}>
                    <span className={styles.term} lang={tag}>
                      {lexeme.text}
                    </span>
                    <span className={styles.gloss}>{lexeme.gloss_en}</span>
                    {when ? (
                      <time className={when === "today" || when === "tomorrow" ? styles.soon : styles.later} dateTime={next_review_at ?? undefined}>
                        {when}
                      </time>
                    ) : null}
                  </li>
                );
              })}
            </ul>
            <p className={styles.note}>Timed by your memory model, just before you&apos;d forget.</p>
          </section>
        ) : null}
      </div>

      {isGuest ? (
        <section className={styles.save} aria-labelledby="save-progress">
          <div>
            <h2 id="save-progress">Save your progress</h2>
            <p>Keep your streak on any device. All it takes is your email.</p>
          </div>
          <Link className="tk-btn" href="/save">
            Save progress
          </Link>
        </section>
      ) : null}

      <div className={styles.actions}>
        <Link className="tk-btn tk-btn-primary tk-btn-block" href={`/learn?lang=${encodeURIComponent(lang)}`}>
          Continue
        </Link>
      </div>
    </main>
  );
}
