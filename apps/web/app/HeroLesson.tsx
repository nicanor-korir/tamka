"use client";

import { Button, ExerciseOption, FeedbackSheet, TrustBadge, type OptionStatus } from "@tamka/ui";
import Link from "next/link";
import { useRef, useState } from "react";
import { PlayButton } from "@/components/audio/PlayButton";
import { gradeDemo, type Demo, type DemoVerdict } from "@/lib/landing/demo";
import styles from "./landing.module.css";

/**
 * The landing hero's playable card (design pass item 1): one verified choose_meaning item from
 * GET /v1/demo/item. Tap an option, Check, and the feedback sheet says whether it was right.
 * Graded here only and never sent: no session, no POST /attempts, no analytics (docs/05 → Demo
 * item). The same option, Check and feedback components as the lesson player, from @tamka/ui,
 * without the player itself. Without JavaScript the card still shows the item and links to the
 * lesson. On the landing it's one slide of HeroSlider (L-01), which hears about each Check.
 */
export function HeroLesson({ demo, lang, onCheck }: { demo: Demo; lang?: string; onCheck?: (verdict: DemoVerdict) => void }) {
  const { item, lesson } = demo;
  const [choice, setChoice] = useState<number | null>(null);
  const [verdict, setVerdict] = useState<DemoVerdict | null>(null);
  const options = useRef<HTMLDivElement>(null);

  const check = () => {
    if (choice === null) return;
    const v = gradeDemo(item, choice);
    setVerdict(v);
    onCheck?.(v); // L-01: the slider moves on to the next language after a beat
  };
  const reset = () => {
    setChoice(null);
    setVerdict(null);
    requestAnimationFrame(() => options.current?.querySelector("button")?.focus());
  };
  const statusOf = (i: number): OptionStatus => {
    if (verdict === null) return choice === i ? "selected" : "idle";
    if (i === item.correct) return "correct";
    return i === choice ? "incorrect" : "idle";
  };
  const answer = item.options[item.correct] ?? "";

  return (
    <section
      className={`tk-card ${styles.lessonCard}`}
      aria-label="Sample lesson"
      data-demo-item={item.id}
      onKeyDown={(e) => {
        // 1–4 pick an option while focus is in the card (the lesson player's shortcut).
        const n = Number(e.key);
        if (verdict === null && Number.isInteger(n) && n >= 1 && n <= item.options.length) setChoice(n - 1);
      }}
    >
      <div className={styles.cardTop} aria-hidden="true">
        <span className="tk-progress">
          <span style={{ width: verdict ? "100%" : "45%" }} />
        </span>
      </div>
      <p className={styles.kicker}>
        {lesson.lang_name} · {lesson.unit_title} · try it
      </p>
      <h2 className={styles.cardTitle}>What does this mean?</h2>
      <div className={styles.sampleRow}>
        <PlayButton url={item.audio_url} text={item.text} source={item.audio_source} />
        <p className={styles.sampleTarget} lang={lang}>
          {item.text}
        </p>
      </div>
      <div ref={options} className={styles.sampleOptions} role="group" aria-label="Answers">
        {item.options.map((text, i) => (
          <ExerciseOption
            key={`${i}-${text}`}
            keyHint={i + 1}
            status={statusOf(i)}
            disabled={verdict !== null}
            onClick={() => setChoice(i)}
          >
            {text}
          </ExerciseOption>
        ))}
      </div>
      {verdict === null ? (
        <Button block disabled={choice === null} onClick={check}>
          Check
        </Button>
      ) : (
        <FeedbackSheet
          className={styles.sheet}
          result={verdict}
          headingLevel={3}
          title={verdict === "correct" ? "Correct!" : "Not quite"}
          actionLabel={verdict === "correct" ? "Again" : "Try again"}
          onAction={reset}
        >
          <b lang={lang}>{item.text}</b> means “{answer}”.{item.explanation ? ` ${item.explanation}` : ""}
        </FeedbackSheet>
      )}
      <div className={styles.cardFoot}>
        {item.trust === "verified" ? (
          <span className={styles.footBadge}>
            <TrustBadge status="verified" />
            <span>Approved by a native speaker</span>
          </span>
        ) : (
          <TrustBadge status={item.trust} />
        )}
        <Link className="tk-link" href={`/lesson/${encodeURIComponent(lesson.id)}`}>
          Try the whole lesson · {lesson.est_minutes} min
        </Link>
      </div>
    </section>
  );
}
