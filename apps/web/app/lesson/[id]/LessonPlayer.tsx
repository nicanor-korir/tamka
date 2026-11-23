"use client";

import {
  AudioSourceLabel,
  Banner,
  Button,
  ExerciseOption,
  FeedbackSheet,
  Icon,
  IconButton,
  ProgressBar,
  SpeakerButton,
  cx,
  type OptionStatus,
} from "@tamka/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useEffectEvent, useLayoutEffect, useMemo, useReducer, useRef, useState, type ReactNode, type RefObject } from "react";
import { ReviewDone } from "@/app/review/session/ReviewDone";
import { ReportButton, TrustInfo } from "@/components/trust/TrustInfo";
import { ApiError, completeLesson, postAttempt } from "@/lib/lesson/api";
import { langTag, languageName, praiseFor, usesTildeVowels } from "@/lib/lesson/language";
import {
  answerFor,
  currentItem,
  hasListeningAhead,
  hintsOf,
  initialLessonState,
  lessonReducer,
  progressOf,
  upcomingAudioUrls,
  type LessonState,
  type Selection,
} from "@/lib/lesson/reducer";
import { saveResult } from "@/lib/lesson/result";
// Offline code loads on demand (M7-02 JS budget: it isn't in the lesson's first load).
import { LESSON_SYNCED_EVENT } from "@/lib/offline/flags";
import type { AnswerKeys } from "@/lib/offline/provisional";
import type { LessonSyncedDetail } from "@/lib/offline/sync";

const loadOffline = () =>
  Promise.all([import("@/lib/offline/provisional"), import("@/lib/offline/queue"), import("@/lib/offline/sync")]).then(
    ([provisional, queue, sync]) => ({ gradeProvisionally: provisional.gradeProvisionally, defaultStore: queue.defaultStore, syncNow: sync.syncNow }),
  );
const syncNow = () => import("@/lib/offline/sync").then((m) => m.syncNow());
import { exitHref, runPayload, type PlayerSource } from "@/lib/lesson/source";
import { isListeningSkipped, skipListening } from "@/lib/lesson/skipListening";
import { SPECIAL_LETTERS, insertAtCaret, markDiff, nfc, nfcCaret } from "@/lib/lesson/text";
import type { AttemptResult, ItemDTO } from "@/lib/lesson/types";
import { completeReview } from "@/lib/review/api";
import type { ReviewCompleteResult } from "@/lib/review/types";
import { reportTarget } from "@/lib/trust/target";
import styles from "./lesson.module.css";

const SLOW_RATE = 0.7;

const message = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

/** One <audio> element per player; replays restart from the top. */
function useAudio(): (url: string, rate?: number) => void {
  const ref = useRef<HTMLAudioElement | null>(null);
  useEffect(() => {
    const audio = ref;
    return () => audio.current?.pause();
  }, []);
  return useCallback((url: string, rate = 1) => {
    try {
      const audio = (ref.current ??= new Audio());
      if (audio.src !== url) audio.src = url;
      audio.defaultPlaybackRate = rate;
      audio.playbackRate = rate;
      audio.currentTime = 0;
      void audio.play()?.catch(() => undefined);
    } catch {
      // Autoplay policy or an unsupported clip: the learner can still answer.
    }
  }, []);
}

/**
 * Preloads clips (M7-02: "audio preloaded per item"): an <audio preload="auto"> per URL, kept for
 * the run so the browser holds the bytes. Skipped when the learner asked the browser to save data.
 */
function usePreloadAudio(urls: string[]): void {
  const cache = useRef(new Map<string, HTMLAudioElement>());
  const key = urls.join("\n");
  useEffect(() => {
    const connection = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection;
    if (connection?.saveData) return;
    for (const url of key ? key.split("\n") : []) {
      if (cache.current.has(url)) continue;
      try {
        const audio = new Audio();
        audio.preload = "auto";
        audio.src = url;
        cache.current.set(url, audio);
      } catch {
        // No audio support (or a test environment): Play will fetch on demand.
      }
    }
  }, [key]);
}

/** M7-02: added to the feedback of an answer graded on the device (it's in the same live region). */
export const OFFLINE_NOTE = "Saved offline. We'll check it when you're back online.";
/** M7-02: the lesson ended offline; its answers and completion wait in the queue. No numbers are invented. */
export const OFFLINE_DONE_COPY = "Your answers are saved on this device. We'll check them and update your progress when you're back online.";
export const SYNCED_COPY = "You're back online. Your answers are checked and your progress is saved.";
export const SYNC_FAILED_COPY = "Your answers are saved, but we couldn't complete this lesson run. Play it again to finish it.";

/** Stale stores and failed network calls throw plain errors; the API's own refusals are ApiErrors. */
const isNetworkError = (e: unknown): boolean => !(e instanceof ApiError);

/**
 * "Available offline" (M7-02): once the lesson shows, fetch its answer key in the background and
 * have the service worker cache the lesson. The key lives in a ref, never in React state or the
 * UI; it is only read to grade provisionally when POST /attempts can't reach the server.
 */
function useOfflineLesson(enabled: boolean, lessonId: string, audio: string[]): { keys: RefObject<AnswerKeys | null>; ready: boolean } {
  const keys = useRef<AnswerKeys | null>(null);
  const [ready, setReady] = useState(false);
  const audioKey = audio.join("\n");
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    const start = () => {
      void (async () => {
        const { fetchOfflineLesson, cacheLessonOffline } = await import("@/lib/offline/cache");
        const offline = await fetchOfflineLesson(lessonId);
        if (cancelled || !offline) return;
        keys.current = offline.keys;
        // Load the offline modules while still online: in memory for this run, and in the service
        // worker's static cache for an offline reload.
        await loadOffline().catch(() => undefined);
        if (navigator.onLine === false) return;
        const cached = await cacheLessonOffline(lessonId, offline.body, audioKey ? audioKey.split("\n") : []);
        if (!cancelled && cached) setReady(true);
      })();
    };
    // After first paint, when the browser is idle.
    const idle = typeof window.requestIdleCallback === "function";
    const handle = idle ? window.requestIdleCallback(start, { timeout: 2000 }) : window.setTimeout(start, 50);
    return () => {
      cancelled = true;
      if (idle) window.cancelIdleCallback(handle);
      else window.clearTimeout(handle);
    };
  }, [enabled, lessonId, audioKey]);
  return { keys, ready };
}

type SyncState = "online" | "pending" | "synced" | "failed";

/** Shown on the first item after the server resumed an unfinished lesson run. */
export const resumedCopy = (done: number, total: number): string => `Picking up where you left off: ${done} of ${total} done.`;

/** Words that differ between a lesson run and a review run. */
const COPY = {
  lesson: { noun: "lesson", quit: "Quit lesson", progress: "Lesson progress", finished: "Lesson finished" },
  review: { noun: "review", quit: "Quit review", progress: "Review progress", finished: "Review finished" },
} as const;

/**
 * The M2-04 lesson player: choose_meaning, choose_target, listen_type and match_pairs. It also
 * plays review sessions (M4-02): same items, re-queue rule and keys; attempts carry
 * `context: "review"` and the end posts /reviews/complete and shows the review-done state.
 */
export function LessonPlayer({ source }: { source: PlayerSource }) {
  const router = useRouter();
  const [state, dispatch] = useReducer(lessonReducer, initialLessonState);
  const payload = useMemo(() => runPayload(source), [source]);
  const { lesson } = payload;
  const copy = COPY[source.kind];
  const exit = exitHref(source);
  const item = currentItem(state);
  const answer = answerFor(state);
  const progress = progressOf(state);
  const lang = langTag(lesson.lang);
  const play = useAudio();
  usePreloadAudio(upcomingAudioUrls(state));
  const lessonAudio = useMemo(() => payload.items.flatMap((i) => (i.audio_url ? [i.audio_url] : [])), [payload]);
  // Review sessions aren't cached for offline use (M7-02 covers the current lesson).
  const offline = useOfflineLesson(source.kind === "lesson", lesson.id, lessonAudio);

  // loading → answering on the client: the clock and the "Can't listen now" skip live in the
  // browser, so the server render (and hydration) stay in the loading state.
  useEffect(() => {
    const now = Date.now();
    dispatch({ type: "loaded", payload, now, skipListening: isListeningSkipped(now) });
  }, [payload]);

  const inFlight = useRef(false);
  const promptRef = useRef<HTMLHeadingElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const sheetRef = useRef<HTMLDivElement>(null);
  const quitRef = useRef<HTMLButtonElement>(null);
  const pendingCaret = useRef<number | null>(null);

  const check = async () => {
    if (state.phase !== "answering" || state.quitOpen || !item || !answer || inFlight.current) return;
    inFlight.current = true;
    dispatch({ type: "check" });
    const attempt = {
      item_id: item.id,
      item_revision: item.revision,
      answer,
      latency_ms: Math.max(0, Date.now() - state.itemShownAt),
      // Wrong match_pairs taps; the server recounts from the tap log (CLAUDE.md rule 8).
      hints_used: hintsOf(state),
      client_ts: new Date().toISOString(),
    };
    // Offline (M7-02): grade on the device against the cached key and queue the raw attempt; the
    // server re-grades it when it syncs and logs only its own verdict (CLAUDE.md rule 8).
    const answerOffline = async (): Promise<boolean> => {
      if (source.kind !== "lesson") return false;
      const mods = await loadOffline().catch(() => null);
      if (!mods) return false;
      const provisional = mods.gradeProvisionally(item, answer, offline.keys.current?.get(item.id), attempt.hints_used);
      if (!provisional) return false;
      try {
        await mods.defaultStore().add({ kind: "attempt", body: { ...attempt, context: source.kind }, queuedAt: Date.now() });
      } catch {
        return false; // no IndexedDB (e.g. a locked-down private window): report the network error
      }
      dispatch({ type: "graded", result: provisional, offline: true });
      return true;
    };
    try {
      if (state.queuedOffline) {
        // Earlier answers of this run still wait: send them first, so the server sees them in order.
        const flushed = await syncNow().catch(() => null);
        if ((!flushed || flushed.remaining > 0) && (await answerOffline())) return;
      }
      const result = await postAttempt(attempt, source.kind);
      dispatch({ type: "graded", result });
    } catch (e) {
      if (!(isNetworkError(e) && (await answerOffline()))) dispatch({ type: "checkFailed", message: message(e) });
    } finally {
      inFlight.current = false;
    }
  };

  const next = () => dispatch({ type: "continue", now: Date.now() });

  const cantListen = () => {
    const now = Date.now();
    skipListening(now);
    dispatch({ type: "skipListening", now });
  };

  // Keys: 1–9 choose an option or tile, Enter checks / continues, Escape asks to quit.
  const onKey = useEffectEvent((e: KeyboardEvent) => {
    if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || state.quitOpen) return;
    const target = e.target instanceof Element ? e.target : null;
    const typing = target?.closest("input, textarea, [contenteditable='true']") != null;
    if (e.key === "Escape") {
      e.preventDefault();
      dispatch({ type: "openQuit" });
      return;
    }
    if (e.key === "Enter") {
      // Let other controls (quit, speaker, key row, tiles) keep their own Enter.
      if (!typing && target?.closest("button, a") && !target.closest("[data-enter='lesson']")) return;
      if (state.phase === "feedback") {
        e.preventDefault();
        next();
      } else if (state.phase === "answering") {
        e.preventDefault();
        void check();
      }
      return;
    }
    if (typing || state.phase !== "answering" || !/^[1-9]$/.test(e.key) || !item) return;
    const n = Number(e.key) - 1;
    if (item.options) {
      e.preventDefault();
      dispatch({ type: "select", index: n });
    } else if (item.pairs) {
      const { left, right } = item.pairs;
      const tile = n < left.length ? left[n] : right[n - left.length];
      if (tile) {
        e.preventDefault();
        dispatch({ type: "tapTile", side: n < left.length ? "left" : "right", id: tile.id });
      }
    }
  });
  useEffect(() => {
    const handler = (e: KeyboardEvent) => onKey(e);
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  // Focus: the input for typing items, else the prompt; Continue when feedback shows.
  const itemKey = `${item?.id ?? ""}:${state.itemShownAt}`;
  useEffect(() => {
    if (state.phase !== "answering") return;
    if (inputRef.current) inputRef.current.focus();
    else promptRef.current?.focus();
    // Only when a new item appears.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [itemKey]);
  useEffect(() => {
    if (state.phase === "feedback") sheetRef.current?.querySelector<HTMLButtonElement>("button")?.focus();
  }, [state.phase]);

  // Keep the caret where the learner was after NFC normalisation or a helper key.
  const typed = state.selection?.kind === "text" ? state.selection.value : "";
  useLayoutEffect(() => {
    const input = inputRef.current;
    if (input && pendingCaret.current !== null) {
      input.setSelectionRange(pendingCaret.current, pendingCaret.current);
      pendingCaret.current = null;
    }
  }, [typed]);

  // Lesson complete: the numbers come from the API, then /lesson/[id]/done shows them.
  // Review complete: the numbers come from /reviews/complete and show in place.
  const [reviewResult, setReviewResult] = useState<ReviewCompleteResult | null>(null);
  const [completeError, setCompleteError] = useState<string | null>(null);
  const [completeTry, setCompleteTry] = useState(0);
  const completing = useRef(false);
  /** M7-02: "pending" once the completion is queued offline; "synced"/"failed" when the queue flushes. */
  const [syncState, setSyncState] = useState<SyncState>("online");
  const queuedOffline = state.queuedOffline;
  const nothingPlayed = state.phase === "complete" && state.finished.length === 0;
  useEffect(() => {
    const sessionId = state.lessonSessionId;
    if (state.phase !== "complete" || nothingPlayed || !sessionId || completing.current) return;
    completing.current = true;
    // The server bounds the run with its own clock (lesson_session_id); duration_ms is display only.
    const duration_ms = Math.max(0, Date.now() - state.startedAtMs);
    // Offline (M7-02): the completion waits in the queue behind its attempts.
    const queueCompletion = async () => {
      await (await loadOffline()).defaultStore().add({ kind: "complete", body: { lesson_id: lesson.id, duration_ms, lesson_session_id: sessionId }, queuedAt: Date.now() });
      setSyncState("pending");
    };
    const finishLesson = async () => {
      if (queuedOffline) {
        const flushed = await syncNow().catch(() => null);
        if (!flushed || flushed.remaining > 0) return queueCompletion();
      }
      try {
        const result = await completeLesson(lesson.id, { duration_ms, lesson_session_id: sessionId });
        saveResult({ lessonId: lesson.id, lang: lesson.lang, title: lesson.title, result });
        router.replace(`/lesson/${encodeURIComponent(lesson.id)}/done`);
      } catch (e) {
        if (!isNetworkError(e)) throw e;
        try {
          await queueCompletion();
        } catch {
          throw e; // nowhere to keep it: show the network error and Try again
        }
      }
    };
    const done = source.kind === "review" ? completeReview({ duration_ms, review_session_id: sessionId }).then(setReviewResult) : finishLesson();
    done.catch((e: unknown) => {
      completing.current = false;
      setCompleteError(message(e));
    });
  }, [state.phase, state.lessonSessionId, state.startedAtMs, nothingPlayed, lesson, router, completeTry, source.kind, queuedOffline]);

  // A queued completion synced (lib/offline/sync.ts, on `online`): the server's numbers are ready.
  useEffect(() => {
    if (syncState !== "pending") return;
    const onSynced = (event: Event) => {
      const { lessonId, result } = (event as CustomEvent<LessonSyncedDetail>).detail;
      if (lessonId !== lesson.id) return;
      if (result) saveResult({ lessonId: lesson.id, lang: lesson.lang, title: lesson.title, result });
      setSyncState(result ? "synced" : "failed");
    };
    // Answers left by an earlier offline visit go now; later ones when the browser is back online.
    // syncNow runs one flush at a time (and across tabs).
    const flush = () => void syncNow().catch(() => undefined);
    window.addEventListener(LESSON_SYNCED_EVENT, onSynced);
    window.addEventListener("online", flush);
    if (navigator.onLine !== false) flush();
    return () => {
      window.removeEventListener(LESSON_SYNCED_EVENT, onSynced);
      window.removeEventListener("online", flush);
    };
  }, [syncState, lesson]);

  const closeQuit = () => {
    dispatch({ type: "closeQuit" });
    quitRef.current?.focus();
  };

  const header = (
    <header className={styles.header}>
      <IconButton ref={quitRef} className={styles.quit} icon="x" label={copy.quit} onClick={() => dispatch({ type: "openQuit" })} />
      <ProgressBar value={progress.value} max={Math.max(progress.max, 1)} label={copy.progress} />
    </header>
  );

  if (state.phase === "loading") {
    return (
      <main id="main" className={styles.shell}>
        {header}
        <div className={styles.body}>
          <p role="status" className={styles.instruction}>
            Loading the {copy.noun}…
          </p>
        </div>
      </main>
    );
  }

  if (reviewResult && source.kind === "review") return <ReviewDone result={reviewResult} lang={source.lang} />;

  if (state.phase === "complete" || !item) {
    return (
      <main id="main" className={styles.shell} data-offline-ready={offline.ready || undefined}>
        {header}
        <div className={styles.body}>
          {nothingPlayed ? (
            <>
              <h1 className={styles.prompt}>{source.kind === "review" ? "Nothing to review right now" : "Nothing to practise right now"}</h1>
              <p className={styles.instruction}>
                {source.kind === "review"
                  ? state.listeningSkipped
                    ? "Every review here needs listening, and you're skipping those for now."
                    : "Your words are holding up. They'll come back here just before they fade."
                  : state.listeningSkipped
                    ? "This lesson only has listening exercises, and you're skipping those for now."
                    : "This lesson has no exercises you can do yet."}
              </p>
              <Link className="tk-btn tk-btn-primary tk-btn-block" href={exit}>
                {source.kind === "review" ? "Back to reviews" : "Back to your path"}
              </Link>
            </>
          ) : syncState !== "online" ? (
            <OfflineDone state={syncState} lessonId={lesson.id} exit={exit} />
          ) : completeError ? (
            <>
              <h1 className={styles.prompt}>{copy.finished}</h1>
              <Banner tone="error">We couldn&apos;t save your results. {completeError}</Banner>
              <Button variant="primary" block onClick={() => { setCompleteError(null); setCompleteTry((n) => n + 1); }}>
                Try again
              </Button>
            </>
          ) : (
            <>
              <h1 className={styles.prompt}>{copy.finished}</h1>
              <p role="status" className={styles.instruction}>
                Saving your results…
              </p>
            </>
          )}
        </div>
        {state.quitOpen ? <QuitDialog noun={copy.noun} onStay={closeQuit} onQuit={() => router.push(exit)} /> : null}
      </main>
    );
  }

  const feedback = state.phase === "feedback" ? state.feedback : null;
  const requeued = feedback?.verdict === "incorrect" && state.queue.slice(1).includes(item.id);
  const kicker = `${languageName(lesson.lang)} · ${item.type === "listen_type" ? "Listening" : source.kind === "review" ? "Review" : lesson.title}`;

  return (
    <main id="main" className={styles.shell} data-item-id={item.id} data-item-type={item.type} data-offline-ready={offline.ready || undefined}>
      {header}
      <div className={styles.body}>
        {source.kind === "lesson" && state.resumed > 0 && state.finished.length === state.resumed ? (
          <p role="status" className={styles.resumed}>
            {resumedCopy(state.resumed, state.total)}
          </p>
        ) : null}
        <div className={styles.kickerRow}>
          <p className={styles.kicker}>{kicker}</p>
          <TrustInfo status={item.trust} origin={item.origin} checkedBy={item.checked_by} report={reportTarget(item, lesson.lang, feedback)} />
        </div>
        <ItemView
          key={itemKey}
          item={item}
          lang={lang}
          lessonLang={lesson.lang}
          selection={state.selection}
          feedback={feedback}
          submitted={state.submitted}
          disabled={state.phase !== "answering"}
          promptRef={promptRef}
          inputRef={inputRef}
          onSelect={(index) => dispatch({ type: "select", index })}
          onTap={(side, id) => dispatch({ type: "tapTile", side, id })}
          onType={(value, caret) => {
            pendingCaret.current = caret;
            dispatch({ type: "type", value });
          }}
          play={play}
        />
        {state.error ? <Banner tone="error">{state.error}</Banner> : null}
      </div>

      {feedback ? (
        <div ref={sheetRef}>
          <Feedback result={feedback} item={item} lang={lang} lessonLang={lesson.lang} requeued={requeued} noun={copy.noun} offline={state.feedbackOffline} onContinue={next} />
        </div>
      ) : (
        <footer className={styles.footer}>
          <Button variant="primary" block disabled={!answer || state.phase !== "answering"} onClick={() => void check()} data-enter="lesson">
            {state.phase === "checking" ? "Checking…" : "Check"}
          </Button>
          {hasListeningAhead(state) ? (
            <Button variant="ghost" block onClick={cantListen}>
              Can&apos;t listen now
            </Button>
          ) : null}
        </footer>
      )}

      {state.quitOpen ? <QuitDialog noun={copy.noun} onStay={closeQuit} onQuit={() => router.push(exit)} /> : null}
    </main>
  );
}

// ───────────── items ─────────────

interface ItemViewProps {
  item: ItemDTO;
  lang: string | undefined;
  lessonLang: string;
  selection: Selection | null;
  feedback: AttemptResult | null;
  submitted: LessonState["submitted"];
  disabled: boolean;
  promptRef: RefObject<HTMLHeadingElement | null>;
  inputRef: RefObject<HTMLInputElement | null>;
  onSelect: (index: number) => void;
  onTap: (side: "left" | "right", id: string) => void;
  onType: (value: string, caret: number | null) => void;
  play: (url: string, rate?: number) => void;
}

function ItemView(props: ItemViewProps) {
  const { item } = props;
  if (item.type === "listen_type") return <ListenType {...props} />;
  if (item.type === "match_pairs") return <MatchPairs {...props} />;
  return <ChooseItem {...props} />;
}

function Prompt({ children, promptRef }: { children: ReactNode; promptRef: ItemViewProps["promptRef"] }) {
  return (
    <h1 ref={promptRef} tabIndex={-1} className={styles.prompt}>
      {children}
    </h1>
  );
}

function AudioComingSoon() {
  return (
    <span className={styles.caption}>
      <Icon name="clock" />
      Audio coming soon
    </span>
  );
}

function ChooseItem({ item, lang, selection, feedback, disabled, promptRef, onSelect, play }: ItemViewProps) {
  const meaning = item.type === "choose_meaning";
  const options = item.options ?? [];
  const picked = selection?.kind === "choice" ? selection.index : null;
  const correctIndex = feedback?.correct_answer == null ? -1 : options.findIndex((o) => nfc(o) === nfc(feedback.correct_answer ?? ""));
  const accepted = feedback?.verdict === "correct" || feedback?.verdict === "almost";

  const statusOf = (i: number): OptionStatus => {
    if (!feedback) return picked === i ? "selected" : "idle";
    if (i === correctIndex || (accepted && i === picked)) return "correct";
    return i === picked ? "incorrect" : "idle";
  };

  return (
    <>
      <Prompt promptRef={promptRef}>{meaning ? "What does this mean?" : "How do you say this?"}</Prompt>
      <div className={styles.card}>
        {meaning && item.audio_url ? (
          <SpeakerButton text={item.prompt.text ?? ""} source={item.audio_source} onClick={() => play(item.audio_url!)} />
        ) : null}
        {meaning ? (
          <span className={styles.target} lang={lang}>
            {item.prompt.text}
          </span>
        ) : (
          <span className={styles.target}>“{item.prompt.text_en}”</span>
        )}
        {meaning && item.audio_url && item.audio_source ? <AudioSourceLabel source={item.audio_source} /> : null}
        {meaning && item.audio_status === "missing" ? <AudioComingSoon /> : null}
      </div>
      <div className={styles.options} role="group" aria-label="Answers">
        {options.map((text, i) => (
          <ExerciseOption
            key={`${i}-${text}`}
            keyHint={i + 1}
            status={statusOf(i)}
            lang={meaning ? undefined : lang}
            disabled={disabled}
            onClick={() => onSelect(i)}
            data-enter="lesson"
          >
            {text}
          </ExerciseOption>
        ))}
      </div>
    </>
  );
}

function ListenType({ item, lang, lessonLang, selection, feedback, disabled, promptRef, inputRef, onType, play }: ItemViewProps) {
  const value = selection?.kind === "text" ? selection.value : "";
  const url = item.audio_url;

  const insert = (letter: string) => {
    const input = inputRef.current;
    const start = input?.selectionStart ?? value.length;
    const end = input?.selectionEnd ?? value.length;
    const next = insertAtCaret(value, start, end, letter);
    onType(next.value, next.caret);
    input?.focus();
  };

  return (
    <>
      <Prompt promptRef={promptRef}>Type what you hear</Prompt>
      <div className={styles.voiceRow}>
        <IconButton voice icon="speaker" label={item.audio_source === "synthetic" ? "Play the clip (synthetic voice)" : "Play the clip"} disabled={!url} onClick={() => url && play(url)} />
        <button type="button" className={cx("tk-icon-btn", styles.slow)} aria-label="Play slowly, 0.7× speed" disabled={!url} onClick={() => url && play(url, SLOW_RATE)}>
          0.7×
        </button>
      </div>
      {url && item.audio_source ? (
        <p>
          <AudioSourceLabel source={item.audio_source} />
        </p>
      ) : null}
      {item.prompt.hint_en ? <p className={styles.instruction}>Hint: it means “{item.prompt.hint_en}”</p> : null}
      <div className={styles.field}>
        <label htmlFor={`answer-${item.id}`} className={styles.label}>
          Your answer
        </label>
        <input
          ref={inputRef}
          id={`answer-${item.id}`}
          className={cx("tk-input", styles.answer, feedback?.verdict === "almost" && styles.isAlmost)}
          lang={lang}
          value={value}
          readOnly={disabled}
          autoComplete="off"
          autoCapitalize="off"
          autoCorrect="off"
          spellCheck={false}
          onChange={(e) => {
            const raw = e.target.value;
            const composing = (e.nativeEvent as InputEvent).isComposing;
            // NFC on input (CLAUDE.md rule 3), but not mid-composition (dead keys, IMEs).
            if (composing) onType(raw, null);
            else onType(nfc(raw), raw === nfc(raw) ? null : nfcCaret(raw, e.target.selectionStart ?? raw.length));
          }}
        />
      </div>
      {usesTildeVowels(lessonLang) ? (
        <div className={styles.keys} role="group" aria-label="Special letters">
          {SPECIAL_LETTERS.map((letter) => (
            <Button
              key={letter}
              className={styles.key}
              lang={lang}
              aria-label={`Insert ${letter}`}
              disabled={disabled}
              // Keep the input's focus and caret when tapped with a mouse or finger.
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => insert(letter)}
            >
              {letter}
            </Button>
          ))}
        </div>
      ) : null}
    </>
  );
}

/**
 * Two columns of tiles. Picking one tile per side is a tap: matching keys turn both tiles leaf
 * and fade them out; different keys shake them and reset. Instant feedback is provisional: the
 * whole tap log goes to the server, whose verdict is the truth (CLAUDE.md rule 8).
 */
function MatchPairs({ item, lang, selection, disabled, promptRef, onTap }: ItemViewProps) {
  const tiles = item.pairs ?? { left: [], right: [] };
  if (selection?.kind !== "pairs") return null;
  const sel = selection;
  const keyed = tiles.left.length + tiles.right.length <= 9;
  const textOf = (id: string) => [...tiles.left, ...tiles.right].find((t) => t.id === id)?.text ?? "";
  const last = sel.taps[sel.taps.length - 1];
  const announcement = sel.wrong
    ? `${textOf(sel.wrong[0])} and ${textOf(sel.wrong[1])} don't match. Try again.`
    : last && sel.matched.includes(last[0])
      ? `Matched ${textOf(last[0])} with ${textOf(last[1])}.`
      : "";
  // Alternate the shake class so every wrong tap restarts the animation.
  const shake = sel.misses % 2 === 0 ? styles.shakeA : styles.shakeB;

  const column = (side: "left" | "right", list: typeof tiles.left, offset: number) => (
    <div className={styles.column} role="group" aria-label={side === "left" ? languageNameFor(lang) : "English"}>
      {list.map((tile, i) => {
        const matched = sel.matched.includes(tile.id);
        const wrong = sel.wrong?.includes(tile.id) ?? false;
        const selected = sel[side] === tile.id;
        return (
          <button
            key={tile.id}
            type="button"
            className={cx(styles.tile, selected && styles.isSelected, matched && styles.isMatched, wrong && cx(styles.isIncorrect, shake))}
            aria-pressed={matched ? undefined : selected}
            disabled={disabled || matched}
            data-side={side}
            data-state={matched ? "matched" : wrong ? "wrong" : selected ? "selected" : "idle"}
            onClick={() => onTap(side, tile.id)}
          >
            {keyed ? <kbd aria-hidden="true">{offset + i + 1}</kbd> : null}
            <span lang={side === "left" ? lang : undefined} data-text>
              {tile.text}
            </span>
            {matched ? <span className={styles.pairTag}>Correct</span> : wrong ? <span className={styles.pairTag}>Not this one</span> : null}
          </button>
        );
      })}
    </div>
  );

  return (
    <>
      <Prompt promptRef={promptRef}>{item.prompt.instruction ?? "Match the pairs"}</Prompt>
      <p className={styles.instruction}>Tap a word on each side to match them.</p>
      <div className={styles.tiles}>
        {column("left", tiles.left, 0)}
        {column("right", tiles.right, tiles.left.length)}
      </div>
      <p className={styles.srOnly} aria-live="polite">
        {announcement}
      </p>
    </>
  );
}

const languageNameFor = (tag: string | undefined): string =>
  tag === "ki" ? languageName("ki") : tag === "kln" ? languageName("kln-nandi") : tag === "sw" ? languageName("sw") : "Target language";

// ───────────── feedback ─────────────

function Feedback({
  result,
  item,
  lang,
  lessonLang,
  requeued,
  noun,
  offline,
  onContinue,
}: {
  result: AttemptResult;
  item: ItemDTO;
  lang: string | undefined;
  lessonLang: string;
  requeued: boolean;
  noun: string;
  /** Graded on the device (M7-02): say so, in the same live region as the verdict. */
  offline: boolean;
  onContinue: () => void;
}) {
  // choose_meaning answers are English; the other types answer in the target language.
  const answerLang = item.type === "choose_meaning" || item.type === "match_pairs" ? undefined : lang;
  const correct = result.correct_answer ? nfc(result.correct_answer) : null;
  // M5-01/04: the item's provenance and a way to report it, on every verdict.
  const target = reportTarget(item, lessonLang, result);
  const note = offline ? (
    <span className={styles.offlineNote} data-offline-note>
      {OFFLINE_NOTE}
    </span>
  ) : null;
  const extra = (
    <>
      <TrustInfo status={item.trust} origin={item.origin} checkedBy={item.checked_by} report={target} />
      <ReportButton target={target} />
    </>
  );

  if (result.verdict === "incorrect") {
    return (
      <FeedbackSheet result="incorrect" headingLevel={2} className={styles.sheet} title="Not quite" actionLabel="Got it" onAction={onContinue} extra={extra}>
        {correct ? (
          <>
            {item.type === "match_pairs" ? "Correct pairs: " : "Correct answer: "}
            <b lang={answerLang}>{correct}</b>.
          </>
        ) : null}
        {requeued ? ` It'll come back later in this ${noun}.` : null}
        {note}
      </FeedbackSheet>
    );
  }

  if (result.verdict === "almost") {
    const tilde = result.tip?.startsWith("Mind the tilde") ?? false;
    const title = tilde ? "Almost: mind the tilde" : result.tip?.startsWith("Mind the accents") ? "Almost: mind the accents" : "Almost: check your spelling";
    return (
      <FeedbackSheet result="almost" headingLevel={2} className={styles.sheet} title={title} actionLabel="Continue" onAction={onContinue} extra={extra}>
        {correct ? (
          <span lang={answerLang}>
            {markDiff(correct, result.diff).map((seg, i) =>
              seg.wrong ? (
                <b key={i} className={styles.wrongLetter} data-diff="wrong">
                  {seg.text}
                </b>
              ) : (
                <span key={i}>{seg.text}</span>
              ),
            )}
          </span>
        ) : null}
        {tilde ? " The tilde changes the vowel sound." : null}
        {note}
      </FeedbackSheet>
    );
  }

  const praise = praiseFor(lessonLang);
  const lexeme = item.type === "match_pairs" ? undefined : result.lexemes[0];
  return (
    <FeedbackSheet
      result="correct"
      headingLevel={2}
      className={styles.sheet}
      title={praise ? <span lang={lang}>{praise.text}</span> : "Correct"}
      actionLabel="Continue"
      onAction={onContinue}
      extra={extra}
    >
      {praise ? `${praise.translation} ` : null}
      {result.explanation ? (
        result.explanation
      ) : lexeme ? (
        <>
          <b lang={lang}>{lexeme.text}</b>: {lexeme.gloss_en}
        </>
      ) : null}
      {note}
    </FeedbackSheet>
  );
}

/** The end of a lesson finished offline (M7-02): honest about what's pending; no invented numbers. */
function OfflineDone({ state, lessonId, exit }: { state: Exclude<SyncState, "online">; lessonId: string; exit: string }) {
  const lessonHref = `/lesson/${encodeURIComponent(lessonId)}`;
  return (
    <>
      <h1 className={styles.prompt}>{COPY.lesson.finished}</h1>
      {state === "failed" ? (
        <Banner tone="error">{SYNC_FAILED_COPY}</Banner>
      ) : (
        <p role="status" className={styles.instruction}>
          {state === "pending" ? OFFLINE_DONE_COPY : SYNCED_COPY}
        </p>
      )}
      {state === "synced" ? (
        <Link className="tk-btn tk-btn-primary tk-btn-block" href={`${lessonHref}/done`}>
          See your results
        </Link>
      ) : state === "failed" ? (
        <Link className="tk-btn tk-btn-primary tk-btn-block" href={lessonHref}>
          Play this lesson
        </Link>
      ) : null}
      <Link className={state === "pending" ? "tk-btn tk-btn-primary tk-btn-block" : "tk-btn tk-btn-block"} href={exit}>
        Back to your path
      </Link>
    </>
  );
}

function QuitDialog({ noun, onStay, onQuit }: { noun: string; onStay: () => void; onQuit: () => void }) {
  const stayRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    stayRef.current?.focus();
  }, []);

  return (
    <div className={styles.backdrop}>
      <div
        ref={dialogRef}
        className={styles.dialog}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="quit-title"
        aria-describedby="quit-desc"
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            onStay();
          } else if (e.key === "Tab") {
            // Keep focus inside the dialog.
            const buttons = [...(dialogRef.current?.querySelectorAll<HTMLButtonElement>("button") ?? [])];
            const first = buttons[0];
            const last = buttons[buttons.length - 1];
            if (e.shiftKey && document.activeElement === first) {
              e.preventDefault();
              last?.focus();
            } else if (!e.shiftKey && document.activeElement === last) {
              e.preventDefault();
              first?.focus();
            }
          }
        }}
      >
        <h2 id="quit-title">Quit this {noun}?</h2>
        <p id="quit-desc">
          {noun === "review"
            ? "Answers you've checked are saved. Words you didn't get to stay due."
            : "Answers you've checked are saved. You'll start this lesson from the beginning next time."}
        </p>
        <div className={styles.dialogActions}>
          <Button ref={stayRef} variant="primary" block onClick={onStay}>
            Keep learning
          </Button>
          <Button block onClick={onQuit}>
            Quit {noun}
          </Button>
        </div>
      </div>
    </div>
  );
}
