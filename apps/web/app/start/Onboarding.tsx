"use client";

import { Banner, Button, Icon, ProgressBar, TrustBadge } from "@tamka/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useReducer, useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { GREETING, isAvailable, langColorStyle, langTagFor, type Language } from "@/lib/languages";
import { GOALS, LEVELS, MINUTES, canContinue, initialState, reducer, startCourse } from "@/lib/onboarding";
import { REVIEWERS_WANTED, helpWantedCopy, reviewerJoinHref } from "@/lib/reviewers";
import styles from "./start.module.css";

const NOTE: Record<Language["status"], string> = { core: "Core course", beta: "Beta · dialect-tagged", coming_soon: "Coming soon" };

/** Onboarding (design/SCREENS.md → Onboarding): language, goal and daily minutes, level. */
export function Onboarding({ languages, initialLang = null }: { languages: Language[]; initialLang?: string | null }) {
  const router = useRouter();
  const [state, dispatch] = useReducer(reducer, initialLang, initialState);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const firstRender = useRef(true);

  // Move focus to the new step's heading so screen readers hear where they are.
  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    headingRef.current?.focus();
  }, [state.step]);

  const current = languages.find((l) => l.code === state.lang);
  const langName = current?.name ?? "it";
  const ready = canContinue(state);

  const start = async () => {
    if (!ready || busy) return;
    setBusy(true);
    setError(null);
    try {
      router.push(await startCourse(state));
    } catch (e) {
      setBusy(false);
      setError(
        e instanceof ApiError && e.code === "language_not_available"
          ? "That course isn't open yet. Pick another language."
          : "We couldn't start your course. Check your connection and try again.",
      );
    }
  };

  const summary =
    state.step === 1 ? (current ? `Learning ${current.name}` : "Pick one to continue") : state.step === 2 ? `${state.dailyMin} minutes a day` : "About 1 minute to your first word";

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        {state.step === 1 ? (
          <Link className={`tk-icon-btn ${styles.back}`} href="/" aria-label="Back to home">
            <Icon name="chevron-left" />
          </Link>
        ) : (
          <button type="button" className={`tk-icon-btn ${styles.back}`} aria-label="Back" onClick={() => dispatch({ type: "back" })}>
            <Icon name="chevron-left" />
          </button>
        )}
        <ProgressBar value={state.step} max={3} label="Setup progress" />
        <span className={styles.stepCount}>Step {state.step} of 3</span>
      </header>

      <main id="main" className={styles.main}>
        {state.step === 1 ? (
          <>
            <div className={styles.head}>
              <h1 ref={headingRef} tabIndex={-1} className={styles.title}>
                Which language do you want to speak?
              </h1>
              <p className={styles.sub}>You can add more later. Each one has its own path.</p>
            </div>
            <div className={styles.grid} role="group" aria-label="Languages">
              {languages.map((lang) => {
                const greeting = GREETING[lang.code];
                const chip = (
                  <span className="tk-lang" style={langColorStyle(lang.code, lang.color_token)}>
                    <i aria-hidden="true" />
                    {lang.name}
                  </span>
                );
                if (!isAvailable(lang)) {
                  return (
                    <div key={lang.code} className={`${styles.pick} ${styles.soon}`}>
                      {chip}
                      <span className={styles.note}>{NOTE[lang.status]}</span>
                      {REVIEWERS_WANTED.has(lang.code) ? (
                        <Link className={`tk-link ${styles.help}`} href={reviewerJoinHref(lang.code)}>
                          {helpWantedCopy(lang.name)}
                        </Link>
                      ) : null}
                    </div>
                  );
                }
                const on = state.lang === lang.code;
                return (
                  <button
                    key={lang.code}
                    type="button"
                    className={`${styles.pick} ${on ? styles.on : ""}`}
                    aria-pressed={on}
                    onClick={() => dispatch({ type: "lang", lang: lang.code })}
                  >
                    {chip}
                    {greeting ? (
                      <span className={styles.greeting} lang={langTagFor(lang.code)}>
                        “{greeting}”
                      </span>
                    ) : null}
                    <span className={styles.note}>{NOTE[lang.status]}</span>
                  </button>
                );
              })}
            </div>
          </>
        ) : null}

        {state.step === 2 ? (
          <>
            <div className={styles.head}>
              <h1 ref={headingRef} tabIndex={-1} className={styles.title}>
                Why are you learning {langName}?
              </h1>
              <p className={styles.sub}>Every course starts with greetings. Your goal helps us plan what comes next.</p>
            </div>
            <div className={`${styles.grid} ${styles.gridGoals}`} role="group" aria-label="Goal">
              {GOALS.map((goal) => {
                const on = state.goal === goal.id;
                return (
                  <button
                    key={goal.id}
                    type="button"
                    className={`${styles.pick} ${on ? styles.on : ""}`}
                    aria-pressed={on}
                    onClick={() => dispatch({ type: "goal", goal: goal.id })}
                  >
                    <span className={styles.pickTitle}>{goal.title}</span>
                    <span className={styles.note}>{goal.note}</span>
                  </button>
                );
              })}
            </div>
            <div className={styles.minutes}>
              <h2 id="daily-goal" className={styles.h2}>
                Daily goal
              </h2>
              <div className={styles.pills} role="group" aria-labelledby="daily-goal">
                {MINUTES.map((m) => {
                  const on = state.dailyMin === m;
                  return (
                    <button
                      key={m}
                      type="button"
                      className={`${styles.pill} ${on ? styles.on : ""}`}
                      aria-pressed={on}
                      onClick={() => dispatch({ type: "minutes", dailyMin: m })}
                    >
                      {m} min
                    </button>
                  );
                })}
              </div>
            </div>
          </>
        ) : null}

        {state.step === 3 ? (
          <>
            <div className={styles.head}>
              <h1 ref={headingRef} tabIndex={-1} className={styles.title}>
                How much {langName} do you know?
              </h1>
              <p className={styles.sub}>Either way, your first lesson takes about five minutes.</p>
            </div>
            <div className={`${styles.grid} ${styles.gridLevels}`} role="group" aria-label="Level">
              {LEVELS.map((level) => {
                const on = state.level === level.id;
                return (
                  <button
                    key={level.id}
                    type="button"
                    className={`${styles.pick} ${on ? styles.on : ""}`}
                    aria-pressed={on}
                    onClick={() => dispatch({ type: "level", level: level.id })}
                  >
                    <span className={styles.pickTitle}>{level.title}</span>
                    <span className={styles.note}>{level.note}</span>
                  </button>
                );
              })}
            </div>
            <div className={styles.verified}>
              <TrustBadge status="verified" />
              <p>Your first lessons use only sentences approved by native speakers. No account needed to try one.</p>
            </div>
            {error ? <Banner tone="error">{error}</Banner> : null}
          </>
        ) : null}
      </main>

      <footer className={styles.footer}>
        <div className={styles.footerInner}>
          <span className={styles.summary}>{summary}</span>
          {state.step < 3 ? (
            <Button variant="primary" className={styles.cta} disabled={!ready} onClick={() => dispatch({ type: "next" })}>
              Continue
            </Button>
          ) : (
            <Button variant="primary" className={styles.cta} disabled={!ready || busy} aria-busy={busy || undefined} onClick={start}>
              {busy ? "Starting…" : "Start first lesson"}
            </Button>
          )}
        </div>
      </footer>
    </div>
  );
}
