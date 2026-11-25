"use client";

import { AudioSourceLabel, Banner, Button, Icon, ProgressBar, SpeakerButton, cx } from "@tamka/ui";
import Link from "next/link";
import { useEffect, useEffectEvent, useId, useRef, useState, type FormEvent, type ReactNode, type RefObject } from "react";
import { Logo } from "@/components/Logo";
import { ApiError } from "@/lib/api/client";
import { langTag, languageName } from "@/lib/lesson/language";
import { decide, getWordQueue } from "@/lib/trust/api";
import { POS_LABEL, POS_VALUES, registerLabel, type DecisionIn, type Pos, type Queue, type QueueFacet, type TaskSummary, type WordSource } from "@/lib/trust/types";
import {
  SORT_LABEL,
  WORD_REVIEW_REASONS,
  WORD_SOURCE_LABEL,
  approveEffect,
  topicLabel,
  wordEditCorrection,
  wordOutcome,
  wordProgress,
  wordQueueParams,
  wordReviewHref,
  type WordEdit,
  type WordQuery,
  type WordSort,
} from "@/lib/trust/words";
import { LongValue, isLongToken } from "../LongValue";
import { isTyping } from "../TaskCard";
import desk from "../reviewer.module.css";
import styles from "./words.module.css";

export interface WordReviewProps {
  /** The first page of the word queue (GET /reviewer/queue?kind=lexeme&…). */
  initial: Queue;
  query: WordQuery;
}

type Decided = "approve" | "edit" | "reject" | "skip" | "gone";
interface Outcome {
  decision: Decided;
  message: string;
}
interface Entry {
  task: TaskSummary;
  outcome?: Outcome;
}
type Mode = "view" | "reject" | "edit";
type Facets = { topics: QueueFacet[]; sources: QueueFacet[] };

const OUTCOME_TAG: Record<Decided, string> = { approve: "Approved", edit: "Corrected", reject: "Rejected", skip: "Skipped", gone: "Already decided" };
/** Load the next page when this few undecided words are left ahead. */
const PREFETCH = 5;

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

const pickDialect = (dialects: string[] | undefined): string | undefined =>
  dialects && dialects.length > 0 ? (dialects.includes("standard") ? "standard" : dialects[0]) : undefined;

const entriesOf = (q: Queue): Entry[] => q.tasks.map((task) => ({ task }));

/**
 * The next word to show after `from`: the next undecided one; once every page is here, an earlier
 * one you passed with J. -1 = none (yet).
 */
export function nextUndecided(entries: Entry[], from: number, wrap = true): number {
  for (let i = from + 1; i < entries.length; i++) if (!entries[i]!.outcome) return i;
  if (wrap) for (let i = 0; i <= Math.min(from, entries.length - 1); i++) if (!entries[i]!.outcome) return i;
  return -1;
}

/** Where you are: the list's start, a word you moved to, or "after the word you just decided". */
export type Cursor = { start: true } | { at: string } | { after: string };

/** The cursor's index in the list; `entries.length` = past the end (done, or the next page). */
export function locate(entries: Entry[], cursor: Cursor, allLoaded: boolean): number {
  if ("at" in cursor) return Math.max(entries.findIndex((e) => e.task.id === cursor.at), 0);
  if ("after" in cursor) {
    const next = nextUndecided(entries, entries.findIndex((e) => e.task.id === cursor.after), allLoaded);
    return next === -1 ? entries.length : next;
  }
  const first = entries.findIndex((e) => !e.outcome);
  return first === -1 ? entries.length : first;
}

/** The facet counts after one word left the queue. */
function minusOne(facets: Facets, task: TaskSummary): Facets {
  const drop = (list: QueueFacet[], value: string) => list.map((f) => (f.value === value ? { ...f, count: Math.max(f.count - 1, 0) } : f));
  const w = task.word;
  if (!w) return facets;
  return { topics: drop(facets.topics, w.topic ?? "none"), sources: drop(facets.sources, w.source) };
}

/**
 * Word review (R-10; docs/07 → Reviewing words): one word at a time, keyboard first. A approves,
 * E corrects (word, meaning, part of speech), R rejects (then 1 to 4 for the reason), S skips,
 * J / K move on and back. Every decision is its own request through the usual decision endpoint
 * and rules (there's no "approve all"; holding a key down decides nothing more), the result is
 * announced, and focus moves to the next word.
 */
export function WordReview({ initial, query: initialQuery }: WordReviewProps) {
  const id = useId();
  const [query, setQuery] = useState(initialQuery);
  const [entries, setEntries] = useState<Entry[]>(() => entriesOf(initial));
  const [total, setTotal] = useState(initial.total ?? initial.tasks.length);
  const [facets, setFacets] = useState<Facets>(initial.facets ?? { topics: [], sources: [] });
  const [cursor, setCursor] = useState<Cursor>({ start: true });
  const [mode, setMode] = useState<Mode>("view");
  const [busy, setBusy] = useState(false);
  const [exhausted, setExhausted] = useState(false);
  const [loadTick, setLoadTick] = useState(0);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [edit, setEdit] = useState<WordEdit>({ text: "", gloss_en: "", pos: "" });
  const [editError, setEditError] = useState<string | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const doneRef = useRef<HTMLHeadingElement>(null);
  const rejectRef = useRef<HTMLButtonElement>(null);
  const editRef = useRef<HTMLInputElement>(null);
  // M7-01: the shortcut of the button that opened the reason picker or the edit form ("R", "E"),
  // so cancelling returns focus to that button. Null when it was opened with a key.
  const opener = useRef<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  // Set by a decision or a move (never by a new list, so a filter select keeps its focus).
  const focusPending = useRef(false);
  const loading = useRef(false);
  const generation = useRef(0);

  const languages = initial.languages;
  const codes = Object.keys(languages);
  const lead = (initial.leads ?? []).includes(query.lang);
  const dialect = pickDialect(languages[query.lang]);
  const tag = langTag(query.lang);
  const name = languageName(query.lang);
  const decidedCount = entries.filter((e) => e.outcome).length;
  const undecided = entries.filter((e) => !e.outcome).length;
  const allLoaded = exhausted || entries.length >= total;
  const index = locate(entries, cursor, allLoaded);
  const done = undecided === 0 && allLoaded;
  const entry = done ? null : (entries[index] ?? null);
  const scope = query.topic ? topicLabel(query.topic) : query.source ? WORD_SOURCE_LABEL[query.source] : name;

  // Focus follows the word after a decision or a move: its heading, or "All done".
  const showing = done ? "done" : (entry?.task.id ?? "");
  useEffect(() => {
    if (!focusPending.current || !showing) return;
    const target = showing === "done" ? doneRef.current : headingRef.current;
    if (!target) return;
    target.focus();
    focusPending.current = false;
  }, [showing]);
  useEffect(() => () => audioRef.current?.pause(), []);

  // The next page, before the list runs out. Its offset is the number of words here that are still
  // in the queue (decided ones leave it), so nothing is skipped or fetched twice. A page that
  // arrives after the list changed (another language, topic, source or order) is dropped.
  const ahead = entries.slice(index + 1).filter((e) => !e.outcome).length;
  const needMore = !allLoaded && ahead < PREFETCH;
  const loadMore = useEffectEvent(() => {
    if (loading.current) return;
    loading.current = true;
    const gen = generation.current;
    const seen = new Set(entries.map((e) => e.task.id));
    getWordQueue(wordQueueParams(query, undecided))
      .then((page) => {
        if (gen !== generation.current) return;
        if (!page.tasks.some((t) => !seen.has(t.id))) setExhausted(true);
        setEntries((list) => {
          const have = new Set(list.map((e) => e.task.id));
          return [...list, ...page.tasks.filter((t) => !have.has(t.id)).map((task) => ({ task }))];
        });
      })
      .catch(() => {
        if (gen === generation.current) setExhausted(true);
      })
      .finally(() => {
        loading.current = false;
        setLoadTick((n) => n + 1); // look again: this list (or a new one) may need more
      });
  });
  useEffect(() => {
    if (needMore) loadMore();
  }, [needMore, loadTick]);

  const go = (i: number) => {
    const target = entries[i];
    if (!target) return;
    setMode("view");
    setError(null);
    focusPending.current = true;
    setCursor({ at: target.task.id });
  };

  const finish = (outcome: Outcome, task: TaskSummary, retitle?: string) => {
    setEntries((list) => list.map((e) => (e.task.id === task.id ? { task: retitle ? { ...e.task, title: retitle } : e.task, outcome } : e)));
    setFacets((f) => minusOne(f, task));
    setStatus(outcome.message);
    setMode("view");
    focusPending.current = true;
    setCursor({ after: task.id });
  };

  const send = async (body: DecisionIn, reasonLabel = "", retitle?: string) => {
    const current = entry;
    if (!current || current.outcome || busy) return;
    const text = current.task.title || current.task.preview;
    setBusy(true);
    setError(null);
    try {
      const out = await decide(current.task.id, body);
      finish({ decision: body.decision, message: wordOutcome(text, body, out, current.task.word?.needs_lead === true, reasonLabel) }, current.task, retitle);
    } catch (e) {
      if (e instanceof ApiError && (e.code === "already_decided" || e.code === "task_not_found")) {
        finish({ decision: "gone", message: `“${text}” was already decided. Here's the next word.` }, current.task);
      } else {
        setError(failure(e));
      }
    } finally {
      setBusy(false);
    }
  };

  const base = { dialect, reasons: [] };
  const approve = () => void send({ decision: "approve", ...base });
  const skip = () => void send({ decision: "skip", ...base });
  const reject = (r: (typeof WORD_REVIEW_REASONS)[number]) => void send({ decision: "reject", dialect, reasons: [r.value] }, r.label);
  const rememberOpener = (key: "R" | "E") => {
    opener.current = document.activeElement?.getAttribute("aria-keyshortcuts") === key ? key : null;
  };
  const openReject = () => {
    if (!entry || entry.outcome) return;
    rememberOpener("R");
    setMode("reject");
    requestAnimationFrame(() => rejectRef.current?.focus());
  };
  const openEdit = () => {
    if (!entry || entry.outcome) return;
    setEdit({ text: entry.task.title || entry.task.preview, gloss_en: entry.task.subtitle_en ?? "", pos: (POS_VALUES as readonly string[]).includes(entry.task.word?.pos ?? "") ? (entry.task.word!.pos as Pos) : "" });
    setEditError(null);
    rememberOpener("E");
    setMode("edit");
    requestAnimationFrame(() => editRef.current?.focus());
  };
  const cancel = () => {
    setMode("view");
    const key = opener.current;
    requestAnimationFrame(() => ((key && document.querySelector<HTMLElement>(`main [aria-keyshortcuts="${key}"]`)) || headingRef.current)?.focus());
  };
  const saveEdit = (e: FormEvent) => {
    e.preventDefault();
    if (!entry) return;
    const before = { text: entry.task.title || entry.task.preview, gloss_en: entry.task.subtitle_en ?? "", pos: entry.task.word?.pos ?? null };
    const result = wordEditCorrection(before, edit);
    if (!result.ok) {
      setEditError(result.error);
      return;
    }
    void send({ decision: "edit", ...base, correction: result.correction }, "", result.correction.text);
  };

  const onKey = useEffectEvent((e: KeyboardEvent) => {
    // One keypress, one word: a held-down key (repeat) never decides the next word too.
    if (e.defaultPrevented || e.repeat || e.altKey || e.ctrlKey || e.metaKey || mode === "edit" || isTyping(e.target)) return;
    if (!entry || busy) return;
    if (mode === "reject") {
      const reason = WORD_REVIEW_REASONS.find((r) => r.key === e.key);
      if (reason) {
        e.preventDefault();
        reject(reason);
      } else if (e.key === "Escape") {
        e.preventDefault();
        cancel();
      }
      return;
    }
    const k = e.key.toLowerCase();
    const move = k === "j" ? () => go(Math.min(index + 1, entries.length - 1)) : k === "k" ? () => go(Math.max(index - 1, 0)) : null;
    const decideKey = entry.outcome ? null : k === "a" ? approve : k === "e" ? openEdit : k === "r" ? openReject : k === "s" ? skip : null;
    const action = move ?? decideKey;
    if (!action) return;
    e.preventDefault();
    action();
  });
  useEffect(() => {
    const handler = (e: KeyboardEvent) => onKey(e);
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  /** A new list: another language, topic, source or order. The URL follows, so a reload keeps it. */
  const reload = async (next: WordQuery) => {
    setBusy(true);
    setError(null);
    try {
      const page = await getWordQueue(wordQueueParams(next));
      generation.current += 1;
      setQuery(next);
      setEntries(entriesOf(page));
      setTotal(page.total ?? page.tasks.length);
      setFacets(page.facets ?? { topics: [], sources: [] });
      setCursor({ start: true });
      setMode("view");
      setExhausted(false);
      // Focus stays on the filter (arrow keys on a select change it); keys work once you leave it.
      focusPending.current = false;
      const n = page.total ?? page.tasks.length;
      const where = next.topic ? topicLabel(next.topic) : next.source ? WORD_SOURCE_LABEL[next.source] : languageName(next.lang);
      setStatus(`${n === 1 ? "1 word" : `${n} words`} to review in ${where}.`);
      window.history.replaceState(null, "", wordReviewHref(next));
    } catch (e) {
      setError(failure(e));
    } finally {
      setBusy(false);
    }
  };

  const play = (url: string) => {
    try {
      const audio = (audioRef.current ??= new Audio());
      if (audio.src !== url) audio.src = url;
      audio.currentTime = 0;
      void audio.play()?.catch(() => undefined);
    } catch {
      // Unsupported clip.
    }
  };

  const topicOptions = withSelected(facets.topics, query.topic);
  const sourceOptions = withSelected(facets.sources, query.source);
  const allTopics = facets.topics.reduce((n, f) => n + f.count, 0);
  const allSources = facets.sources.reduce((n, f) => n + f.count, 0);
  const position = Math.min(index + 1, total);

  return (
    <div className={desk.page}>
      <header className={desk.top}>
        <div className={`${desk.container} ${desk.topInner}`}>
          <Logo size="sm" href="/learn" />
          <h1 className={styles.title}>Word review</h1>
          <span className={desk.role}>{lead ? `${name} lead` : "Reviewer"}</span>
          {codes.length > 1 ? (
            <div className={desk.langPick}>
              <label htmlFor={`${id}-lang`} className="visually-hidden">
                Language
              </label>
              <select
                id={`${id}-lang`}
                className={`tk-input ${desk.select}`}
                value={query.lang}
                disabled={busy}
                onChange={(e) => void reload({ ...query, lang: e.target.value, topic: "", source: "" })}
              >
                {codes.map((code) => (
                  <option key={code} value={code}>
                    {languageName(code)}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          <Link className="tk-link" href={`/reviewer?lang=${encodeURIComponent(query.lang)}`}>
            Back to the review queue
          </Link>
        </div>
      </header>

      <div className={`${desk.container} ${styles.layout}`}>
        <section className={styles.filters} aria-label="Which words">
          <div className={styles.filter}>
            <label htmlFor={`${id}-topic`} className={desk.label}>
              Topic
            </label>
            <select id={`${id}-topic`} className={`tk-input ${desk.select}`} value={query.topic} disabled={busy} onChange={(e) => void reload({ ...query, topic: e.target.value })}>
              <option value="">All topics ({allTopics})</option>
              {topicOptions.map((f) => (
                <option key={f.value} value={f.value}>
                  {topicLabel(f.value)} ({f.count})
                </option>
              ))}
            </select>
          </div>
          <div className={styles.filter}>
            <label htmlFor={`${id}-source`} className={desk.label}>
              Source
            </label>
            <select
              id={`${id}-source`}
              className={`tk-input ${desk.select}`}
              value={query.source}
              disabled={busy}
              onChange={(e) => void reload({ ...query, source: e.target.value as WordSource | "" })}
            >
              <option value="">All sources ({allSources})</option>
              {sourceOptions.map((f) => (
                <option key={f.value} value={f.value}>
                  {WORD_SOURCE_LABEL[f.value as WordSource] ?? f.value} ({f.count})
                </option>
              ))}
            </select>
          </div>
          <div className={styles.filter}>
            <label htmlFor={`${id}-sort`} className={desk.label}>
              Order
            </label>
            <select id={`${id}-sort`} className={`tk-input ${desk.select}`} value={query.sort} disabled={busy} onChange={(e) => void reload({ ...query, sort: e.target.value as WordSort })}>
              {(Object.keys(SORT_LABEL) as WordSort[]).map((s) => (
                <option key={s} value={s}>
                  {SORT_LABEL[s]}
                </option>
              ))}
            </select>
          </div>
          <div className={styles.progress}>
            <p className={styles.progressText} data-word-progress>
              {total === 0 ? `No words to review in ${scope}` : done ? `All ${total} done in ${scope}` : wordProgress(position, total, scope)}
              {decidedCount > 0 ? <span className={styles.muted}> · {decidedCount} decided</span> : null}
            </p>
            <ProgressBar value={decidedCount} max={Math.max(total, 1)} label={`${decidedCount} of ${total} decided in ${scope}`} />
          </div>
        </section>

        <main id="main" className={styles.main}>
          {/* Every result is said here, politely; errors are an alert. */}
          <p className={styles.status} role="status" aria-live="polite" data-word-status>
            {status}
          </p>
          {error ? <Banner tone="error">{error}</Banner> : null}

          {entry ? (
            <WordCard
              key={entry.task.id}
              entry={entry}
              headingRef={headingRef}
              tag={tag}
              name={name}
              lead={lead}
              busy={busy}
              mode={mode}
              position={wordProgress(position, total, scope)}
              onApprove={approve}
              onSkip={skip}
              onEdit={openEdit}
              onReject={openReject}
              onPrevious={index > 0 ? () => go(index - 1) : undefined}
              onNext={index < entries.length - 1 ? () => go(index + 1) : undefined}
              onPlay={play}
            >
              {mode === "reject" ? (
                <fieldset className={styles.picker}>
                  <legend className={desk.label}>Why reject it? Press 1 to 4</legend>
                  <div className={styles.pickerRow}>
                    {WORD_REVIEW_REASONS.map((r, i) => (
                      <Button key={r.value} ref={i === 0 ? rejectRef : undefined} className={desk.reject} disabled={busy} aria-keyshortcuts={r.key} onClick={() => reject(r)}>
                        <kbd className={styles.kbd} aria-hidden="true">
                          {r.key}
                        </kbd>
                        {r.label}
                      </Button>
                    ))}
                    <Button variant="ghost" onClick={cancel} aria-keyshortcuts="Escape">
                      Cancel <kbd className={styles.kbd} aria-hidden="true">Esc</kbd>
                    </Button>
                  </div>
                </fieldset>
              ) : null}
              {mode === "edit" ? (
                <form
                  className={styles.editForm}
                  aria-labelledby={`${id}-edit-title`}
                  onSubmit={saveEdit}
                  onKeyDown={(e) => {
                    if (e.key === "Escape") {
                      e.preventDefault();
                      cancel();
                    }
                  }}
                >
                  <h3 id={`${id}-edit-title`} className={desk.sectionTitle}>
                    Correct the word
                  </h3>
                  <div className={styles.editRow}>
                    <div className={desk.field}>
                      <label htmlFor={`${id}-text`} className={desk.label}>
                        Word or phrase
                      </label>
                      <input ref={editRef} id={`${id}-text`} className="tk-input" lang={tag} maxLength={80} value={edit.text} onChange={(e) => setEdit((d) => ({ ...d, text: e.target.value }))} />
                    </div>
                    <div className={desk.field}>
                      <label htmlFor={`${id}-gloss`} className={desk.label}>
                        What it means (English)
                      </label>
                      <input id={`${id}-gloss`} className="tk-input" maxLength={200} value={edit.gloss_en} onChange={(e) => setEdit((d) => ({ ...d, gloss_en: e.target.value }))} />
                    </div>
                    <div className={desk.field}>
                      <label htmlFor={`${id}-pos`} className={desk.label}>
                        Part of speech
                      </label>
                      <select id={`${id}-pos`} className={cx("tk-input", desk.select)} value={edit.pos} onChange={(e) => setEdit((d) => ({ ...d, pos: e.target.value as Pos | "" }))}>
                        <option value="">Not set</option>
                        {POS_VALUES.map((p) => (
                          <option key={p} value={p}>
                            {POS_LABEL[p]}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                  {(entry.task.word?.used_by ?? 0) > 0 ? (
                    <p className={styles.muted}>A new spelling sends the lesson items that use this word back to review.</p>
                  ) : null}
                  <p className={styles.muted}>Saving makes a new revision with your approval. Enter saves, Escape cancels.</p>
                  {editError ? (
                    <p className={desk.hint} role="alert">
                      {editError}
                    </p>
                  ) : null}
                  <div className={styles.actions}>
                    <Button type="submit" variant="primary" disabled={busy}>
                      Save correction
                    </Button>
                    <Button variant="ghost" onClick={cancel}>
                      Cancel
                    </Button>
                  </div>
                </form>
              ) : null}
            </WordCard>
          ) : !done ? (
            <p className={styles.muted}>Loading more words…</p>
          ) : (
            <section className={styles.done} aria-labelledby={`${id}-done`}>
              <h2 id={`${id}-done`} ref={doneRef} tabIndex={-1} className={desk.taskTitle}>
                {total === 0 ? `Nothing to review in ${scope}` : `All done in ${scope}`}
              </h2>
              <p>
                {decidedCount > 0
                  ? `You decided ${decidedCount === 1 ? "1 word" : `${decidedCount} words`} here. Thank you!`
                  : "Words you've already decided, and words you suggested, aren't shown again."}
              </p>
              {query.topic || query.source ? (
                <Button onClick={() => void reload({ ...query, topic: "", source: "" })} disabled={busy}>
                  Show every {name} word
                </Button>
              ) : null}
            </section>
          )}

          {entries.length > 0 ? (
            <nav className={styles.list} aria-labelledby={`${id}-list`}>
              <h2 id={`${id}-list`} className={desk.queueTitle}>
                Words in this list
              </h2>
              <ol className={styles.listItems}>
                {entries.map((e, i) => (
                  <li key={e.task.id}>
                    <button
                      type="button"
                      className={styles.listItem}
                      aria-current={i === index && !done ? "true" : undefined}
                      data-task-id={e.task.id}
                      data-outcome={e.outcome?.decision}
                      onClick={() => go(i)}
                    >
                      <span lang={tag} className={styles.listWord}>
                        {e.task.title || e.task.preview}
                      </span>
                      <span className={styles.listGloss}>{e.task.subtitle_en}</span>
                      {e.outcome ? (
                        <span className={styles.outcomeTag} data-tone={e.outcome.decision}>
                          {OUTCOME_TAG[e.outcome.decision]}
                        </span>
                      ) : null}
                    </button>
                  </li>
                ))}
              </ol>
            </nav>
          ) : null}
        </main>

        <aside className={styles.keys} aria-labelledby={`${id}-keys`}>
          <h2 id={`${id}-keys`} className={desk.guideTitle}>
            Keys
          </h2>
          <dl className={desk.keys}>
            {[
              ["A", "Approve"],
              ["E", "Correct the word"],
              ["R", "Reject, then 1 to 4 for why"],
              ["S", "Not sure, skip"],
              ["J", "Next word"],
              ["K", "Previous word"],
              ["Esc", "Cancel"],
            ].map(([k, label]) => (
              <div key={k}>
                <dt>
                  <kbd>{k}</kbd>
                </dt>
                <dd>{label}</dd>
              </div>
            ))}
          </dl>
          <p className={styles.muted}>One key, one word: holding a key down decides nothing more, and there&apos;s no &ldquo;approve all&rdquo;.</p>
          <p className={styles.muted}>Never approve a word you&apos;re unsure of. Skip it: another reviewer will see it.</p>
        </aside>
      </div>
    </div>
  );
}

/** Facets plus the selected value, so the select always shows what's chosen (even at 0). */
function withSelected(list: QueueFacet[], selected: string): QueueFacet[] {
  return !selected || list.some((f) => f.value === selected) ? list : [...list, { value: selected, count: 0 }];
}

interface WordCardProps {
  entry: Entry;
  headingRef: RefObject<HTMLHeadingElement | null>;
  tag: string | undefined;
  name: string;
  lead: boolean;
  busy: boolean;
  mode: Mode;
  position: string;
  onApprove: () => void;
  onSkip: () => void;
  onEdit: () => void;
  onReject: () => void;
  onPrevious?: () => void;
  onNext?: () => void;
  onPlay: (url: string) => void;
  children?: ReactNode;
}

/** One word: what it is, where it came from, what approving it does, and the four decisions. */
function WordCard({ entry, headingRef, tag, name, lead, busy, mode, position, onApprove, onSkip, onEdit, onReject, onPrevious, onNext, onPlay, children }: WordCardProps) {
  const id = useId();
  const { task, outcome } = entry;
  const w = task.word;
  const text = task.title || task.preview;
  const candidate = w?.source === "ai-candidate";
  const variants = w?.variants ?? [];
  return (
    <article className={styles.card} aria-labelledby={`${id}-word`} data-task-id={task.id} data-lexeme-id={task.lexeme_id ?? undefined} data-outcome={outcome?.decision}>
      <div className={styles.head}>
        <h2 id={`${id}-word`} ref={headingRef} tabIndex={-1} className={styles.word}>
          <span className="visually-hidden">{`${name} word, ${position}: `}</span>
          <span lang={tag}>{text}</span>
        </h2>
        {w?.audio_url ? (
          <span className={styles.audio}>
            <SpeakerButton text={text} source={w.audio_source ?? undefined} onClick={() => onPlay(w.audio_url!)} />
            {w.audio_source ? <AudioSourceLabel source={w.audio_source} /> : null}
          </span>
        ) : (
          <span className={styles.noClip}>No clip yet</span>
        )}
      </div>
      <p className={styles.gloss}>{task.subtitle_en}</p>

      <dl className={styles.facts}>
        <div>
          <dt>Part of speech</dt>
          <dd>{w?.pos ? (POS_LABEL[w.pos as Pos] ?? w.pos) : "Not set"}</dd>
        </div>
        <div>
          <dt>How polite</dt>
          <dd>{registerLabel(w?.register ?? "neutral")}</dd>
        </div>
        <div>
          <dt>Topic</dt>
          <dd>{topicLabel(w?.topic)}</dd>
        </div>
        <div>
          <dt>Source</dt>
          <dd>{w ? WORD_SOURCE_LABEL[w.source] : "Not recorded"}</dd>
        </div>
        {candidate ? (
          <>
            <div>
              <dt>Model&apos;s confidence</dt>
              <dd>{typeof w?.confidence === "number" ? `${Math.round(w.confidence * 100)}%` : "Not given"}</dd>
            </div>
            <div>
              <dt>Batch</dt>
              <dd className={desk.mono}>{w?.run_id ? isLongToken(w.run_id) ? <LongValue value={w.run_id} label="Batch" /> : w.run_id : "Not recorded"}</dd>
            </div>
          </>
        ) : null}
        {w?.form_short ? (
          <div>
            <dt>Short form</dt>
            <dd lang={tag}>{w.form_short}</dd>
          </div>
        ) : null}
        {variants.length > 0 ? (
          <div>
            <dt>{variants.length === 1 ? "Variant" : "Variants"}</dt>
            <dd lang={tag}>{variants.join(", ")}</dd>
          </div>
        ) : null}
        {w && w.used_by > 0 ? (
          <div>
            <dt>Used in</dt>
            <dd>{w.used_by === 1 ? "1 lesson item" : `${w.used_by} lesson items`}</dd>
          </div>
        ) : null}
      </dl>
      {candidate ? <p className={styles.muted}>Proposed by an AI model, which can invent words. Check it exists and means this.</p> : null}
      {w?.notes ? (
        <p className={styles.notes}>
          <b>Notes:</b> {w.notes}
        </p>
      ) : null}

      <div className={styles.rule} data-approve-effect>
        <p>
          <b>
            {task.approvals} of {task.approvals_needed}
          </b>{" "}
          {task.approvals_needed === 1 ? "approval needed (owner-seeded)" : "approvals"}
        </p>
        {outcome ? null : (
          <p className={styles.effect}>
            {lead ? <Icon name="shield-check" /> : null}
            {approveEffect(task, { needs_lead: w?.needs_lead === true }, lead)}
          </p>
        )}
        {w?.needs_lead ? (
          <p className={styles.muted} data-needs-lead>
            {`An AI-proposed ${name} word: a lead must approve it before learners see it.`}
          </p>
        ) : null}
      </div>

      {outcome ? (
        <p className={styles.outcome} data-tone={outcome.decision}>
          {outcome.message}
        </p>
      ) : mode === "view" ? (
        <div className={styles.actions}>
          <Button variant="primary" disabled={busy} aria-keyshortcuts="A" onClick={onApprove}>
            <Icon name="check" />
            Approve <kbd className={styles.kbd} aria-hidden="true">A</kbd>
          </Button>
          <Button disabled={busy} aria-keyshortcuts="E" onClick={onEdit}>
            Correct <kbd className={styles.kbd} aria-hidden="true">E</kbd>
          </Button>
          <Button className={desk.reject} disabled={busy} aria-keyshortcuts="R" onClick={onReject}>
            Reject <kbd className={styles.kbd} aria-hidden="true">R</kbd>
          </Button>
          <Button variant="ghost" disabled={busy} aria-keyshortcuts="S" onClick={onSkip}>
            Not sure, skip <kbd className={styles.kbd} aria-hidden="true">S</kbd>
          </Button>
        </div>
      ) : null}
      {children}

      <div className={styles.moves}>
        <Button variant="ghost" disabled={!onPrevious} aria-keyshortcuts="K" onClick={onPrevious}>
          Previous <kbd className={styles.kbd} aria-hidden="true">K</kbd>
        </Button>
        <Button variant="ghost" disabled={!onNext} aria-keyshortcuts="J" onClick={onNext}>
          Next <kbd className={styles.kbd} aria-hidden="true">J</kbd>
        </Button>
      </div>
    </article>
  );
}
