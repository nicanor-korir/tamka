"use client";

/**
 * L-01: the landing hero's try-it slider, one slide per live language (`DEMO_LANGS`). The rules,
 * kept here so they're unit-tested without the page (test/landing-slider.test.tsx):
 *
 * - Auto-advance: while playing, the next slide shows `intervalMs` (5 s) after the current one
 *   appeared, wrapping from the last to the first. Never under reduced motion (the OS setting or
 *   Settings → Reduce motion), and never with a single slide.
 * - Any interaction with the card (hover, focus, tap, a key, picking an answer) stops it for good:
 *   the card is never pulled away while someone is using it. Only the Play control restarts it.
 * - Finishing a question (Check) moves on after a short beat (`beatMs`) to the next slide not yet
 *   finished; after the last one nothing moves (the "Try the whole lesson" link is right there).
 *   A tap or key in the card during the beat (e.g. "Try again") cancels the move. Under reduced
 *   motion nothing moves by itself, finished or not; the language buttons still switch slides.
 */
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

export type MoveReason = "auto" | "finished";

export interface SliderOptions {
  count: number;
  /** Time a slide stays before auto-advance (WCAG 2.2.2 applies beyond 5 s: there's a pause control). */
  intervalMs?: number;
  /** The beat between finishing a question and the next slide. */
  beatMs?: number;
  /** Called just before the slider moves by itself, while the old slide is still shown. */
  onMove?: (from: number, to: number, reason: MoveReason) => void;
}

export const AUTO_ADVANCE_MS = 5_000;
export const FINISHED_BEAT_MS = 2_500;

/** The next slide after `from` that isn't finished, wrapping; null when every other one is. */
export function nextUnfinished(from: number, count: number, finished: ReadonlySet<number>): number | null {
  for (let step = 1; step < count; step++) {
    const i = (from + step) % count;
    if (!finished.has(i)) return i;
  }
  return null;
}

const REDUCE_QUERY = "(prefers-reduced-motion: reduce)";

/** prefers-reduced-motion, or Reduce motion forced on in /settings (`html[data-motion=reduce]`). */
export function reducedMotionNow(): boolean {
  if (typeof window === "undefined") return true;
  return document.documentElement.getAttribute("data-motion") === "reduce" || Boolean(window.matchMedia?.(REDUCE_QUERY).matches);
}

function subscribeReducedMotion(onChange: () => void): () => void {
  const mq = window.matchMedia?.(REDUCE_QUERY);
  mq?.addEventListener?.("change", onChange);
  return () => mq?.removeEventListener?.("change", onChange);
}

/** Reduced motion, live. On the server and while hydrating it's true, so nothing moves before the client knows. */
export function useReducedMotion(): boolean {
  return useSyncExternalStore(subscribeReducedMotion, reducedMotionNow, () => true);
}

export function useHeroSlider({ count, intervalMs = AUTO_ADVANCE_MS, beatMs = FINISHED_BEAT_MS, onMove }: SliderOptions) {
  const reduced = useReducedMotion();
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [pending, setPending] = useState<number | null>(null);
  const finished = useRef(new Set<number>());
  const moveRef = useRef(onMove);
  useEffect(() => {
    moveRef.current = onMove;
  });

  const rotating = playing && !reduced && count > 1;

  // Auto-advance: restarts whenever a slide appears (index changes) or rotation resumes.
  useEffect(() => {
    if (!rotating || pending !== null) return;
    const t = setTimeout(() => {
      const to = (index + 1) % count;
      moveRef.current?.(index, to, "auto");
      setIndex(to);
    }, intervalMs);
    return () => clearTimeout(t);
  }, [rotating, pending, index, count, intervalMs]);

  // The beat after a finished question.
  useEffect(() => {
    if (pending === null) return;
    const t = setTimeout(() => {
      moveRef.current?.(index, pending, "finished");
      setIndex(pending);
      setPending(null);
    }, beatMs);
    return () => clearTimeout(t);
  }, [pending, index, beatMs]);

  /** Hover, focus, a tap or a key in the card: auto-advance stops for good. */
  const interact = useCallback(() => setPlaying(false), []);
  /** A tap or key in the card: also cancels a move that's waiting out its beat. */
  const press = useCallback(() => {
    setPlaying(false);
    setPending(null);
  }, []);
  /** The visitor checked an answer on slide `i`. */
  const finish = useCallback(
    (i: number) => {
      finished.current.add(i);
      setPlaying(false);
      setPending(reduced ? null : nextUnfinished(i, count, finished.current));
    },
    [count, reduced],
  );
  /** A language button: show that slide; rotation stops. */
  const go = useCallback((i: number) => {
    setPlaying(false);
    setPending(null);
    setIndex(i);
  }, []);
  /** The pause/play control. */
  const toggle = useCallback(() => {
    setPending(null);
    setPlaying((p) => !p);
  }, []);

  return { index, playing, rotating, reduced, interact, press, finish, go, toggle };
}
