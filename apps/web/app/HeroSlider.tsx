"use client";

import type { CSSProperties } from "react";
import { useCallback, useEffect, useRef } from "react";
import type { Demo } from "@/lib/landing/demo";
import { useHeroSlider, type MoveReason } from "@/lib/landing/slider";
import { HeroLesson } from "./HeroLesson";
import styles from "./landing.module.css";

export interface HeroSlide {
  demo: Demo;
  /** BCP 47 tag for the target text. */
  lang?: string;
  /** `--c` for the language button (langColorStyle). */
  color: CSSProperties;
}

/**
 * L-01: the hero's try-it card as a small carousel, one verified sample per live language
 * (`DEMO_LANGS`, each from GET /v1/demo/item?lang=). The rules live in `useHeroSlider`
 * (lib/landing/slider.ts). WAI-ARIA carousel pattern: `aria-roledescription` carousel/slide,
 * language buttons to jump between slides, a pause/play control (WCAG 2.2.2), and the slides are
 * `aria-live="off"` while rotating and `"polite"` otherwise. Hidden slides are inert. Under
 * reduced motion slides swap without moving and nothing advances by itself (the control is hidden
 * by CSS, so the server render already matches). Without JavaScript the first slide works as before.
 */
export function HeroSlider({ slides }: { slides: HeroSlide[] }) {
  const refs = useRef<Array<HTMLDivElement | null>>([]);
  const refocus = useRef(false);
  const onMove = useCallback((from: number, _to: number, reason: MoveReason) => {
    // After a finished question, focus was on the feedback's button: follow the card it moves to,
    // instead of losing focus to <body> when the old slide turns inert.
    refocus.current = reason === "finished" && Boolean(refs.current[from]?.contains(document.activeElement));
  }, []);
  const { index, playing, rotating, interact, press, finish, go, toggle } = useHeroSlider({ count: slides.length, onMove });

  useEffect(() => {
    if (!refocus.current) return;
    refocus.current = false;
    refs.current[index]?.focus({ preventScroll: true });
  }, [index]);

  if (slides.length === 1) return <HeroLesson demo={slides[0]!.demo} lang={slides[0]!.lang} />;

  return (
    <section className={styles.slider} aria-roledescription="carousel" aria-label="Try a sample question">
      <div
        className={styles.slides}
        aria-live={rotating ? "off" : "polite"}
        onPointerEnter={interact}
        onFocus={interact}
        onPointerDown={press}
        onKeyDown={press}
      >
        {slides.map((s, i) => (
          <div
            key={s.demo.lesson.lang}
            ref={(el) => {
              refs.current[i] = el;
            }}
            className={styles.slide}
            role="group"
            aria-roledescription="slide"
            aria-label={`${s.demo.lesson.lang_name}, ${i + 1} of ${slides.length}`}
            aria-hidden={i === index ? undefined : true}
            inert={i !== index}
            tabIndex={-1}
            data-side={i < index ? "before" : i > index ? "after" : undefined}
            data-lang={s.demo.lesson.lang}
          >
            <HeroLesson demo={s.demo} lang={s.lang} onCheck={() => finish(i)} />
          </div>
        ))}
      </div>
      <div className={styles.sliderControls}>
        <div className={styles.sliderPicker} role="group" aria-label="Sample language">
          {slides.map((s, i) => (
            <button
              key={s.demo.lesson.lang}
              type="button"
              className={`tk-lang ${styles.slideButton}`}
              style={s.color}
              aria-current={i === index ? "true" : undefined}
              onClick={() => go(i)}
            >
              <i aria-hidden="true" />
              {s.demo.lesson.lang_name}
            </button>
          ))}
        </div>
        <button type="button" className={`tk-btn tk-btn-ghost ${styles.rotation}`} onClick={toggle}>
          {playing ? "Pause slides" : "Play slides"}
        </button>
      </div>
    </section>
  );
}
