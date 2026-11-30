"use client";

import { Banner, Button, LANGUAGE_TAG, ProgressBar, Tag, type BannerTone } from "@tamka/ui";
import Link from "next/link";
import { useRef, useState } from "react";
import { Logo } from "@/components/Logo";
import { ApiError } from "@/lib/api/client";
import { langTag, languageName } from "@/lib/lesson/language";
import { QUEUE_LIMIT, decide, getQueue, getTask, type QueueKind } from "@/lib/trust/api";
import { isItemTask, isLexemeKind, type ConsentStatus, type DecisionIn, type DecisionOut, type Queue, type TaskDetail, type TaskSummary } from "@/lib/trust/types";
import { LexemeTaskCard } from "./LexemeTaskCard";
import { typeLabel } from "./ProposedItem";
import { KIND_LABEL, TaskCard } from "./TaskCard";
import styles from "./reviewer.module.css";
import { VoiceConsentStatus } from "./voice/VoiceConsentStatus";

export interface ReviewerDeskProps {
  queue: Queue;
  /** "" = all the reviewer's languages. */
  lang: string;
  task: TaskDetail | null;
  /** GET /reviewer/voice-consent (M7-08); the "Your voice" box is left out when missing. */
  voice?: ConsentStatus | null;
  /** P7: a newly invited reviewer arrived from the invitation email (`?welcome=1`). */
  welcome?: boolean;
  /** P7: a lead or admin: link to /reviewer/applications. */
  canManage?: boolean;
  /** A-01: an admin: link to the admin console (/admin). */
  isAdmin?: boolean;
  /** A4 (C-01): {lang: the dialect or area they gave at sign-up}, shown in the header. */
  areas?: Record<string, string>;
}

type Notice = { tone: BannerTone; text: string } | null;

/** What happened, in words (docs/05 → Trust loop → Decision rules). */
export function decisionMessage(decision: DecisionIn["decision"], out: DecisionOut): string {
  const left = Math.max(out.approvals_needed - out.approvals, 0);
  if (out.target === "lexeme") {
    switch (decision) {
      case "approve":
        return out.task_status === "resolved" && out.item_trust === "verified"
          ? "Approved. The word is verified now: it joins the lexicon, and lessons that use it can reach learners."
          : `Approved: ${out.approvals} of ${out.approvals_needed} approvals. Another reviewer checks the word next.`;
      case "edit":
        return out.item_trust === "verified"
          ? `Correction saved as revision ${out.item_revision} and verified.`
          : `Correction saved as revision ${out.item_revision}. It has your approval (${out.approvals} of ${out.approvals_needed}) and needs ${left} more.`;
      case "reject":
        return "Rejected. Learners won't see this word, or any lesson item that uses it.";
      default:
        return "Skipped. Another reviewer will see it.";
    }
  }
  switch (decision) {
    case "approve":
      // A reported item is verified already: only a resolved task means "enough approvals".
      return out.task_status === "resolved" && out.item_trust === "verified"
        ? "Approved. It's verified now, so learners will see it in lessons."
        : `Approved: ${out.approvals} of ${out.approvals_needed} approvals. Another reviewer checks it next.`;
    case "edit":
      return out.item_trust === "verified"
        ? `Correction saved as revision ${out.item_revision} and verified.`
        : `Correction saved as revision ${out.item_revision}. It has your approval (${out.approvals} of ${out.approvals_needed}) and needs ${left} more.`;
    case "reject":
      return "Rejected. It's out of lessons, and anyone who reported it will hear back.";
    default:
      return "Skipped. Another reviewer will see it.";
  }
}

/** A queue card's title (target-language text) and subtitle (English meaning · exercise type). */
export function queueCardText(t: TaskSummary): { title: string; titleLang: string | undefined; subtitle: string } {
  const type = isLexemeKind(t.kind) ? (t.kind === "new_lexeme" ? "Suggested word" : "Lexicon word") : typeLabel(t.item_type);
  return {
    title: t.title || t.preview,
    // The shared tag map wins for a language it knows: Sheng has no valid BCP 47 tag, so it gets
    // no `lang` attribute (axe valid-lang) even when the API echoes its code.
    titleLang: t.lang in LANGUAGE_TAG ? langTag(t.lang) : t.title_lang || undefined,
    subtitle: t.subtitle_en ? `${t.subtitle_en} · ${type}` : type,
  };
}

/** A4: "Your area: Kapsabet (Nandi)" for the language shown (all of them when none is picked). */
export function myAreas(areas: Record<string, string>, lang: string): string {
  const shown = Object.entries(areas).filter(([code]) => !lang || code === lang);
  if (shown.length === 0) return "";
  return `Your area: ${shown.map(([code, area]) => `${area} (${languageName(code)})`).join(", ")}`;
}

/** R-14: the language "Sign off lessons" opens: the one shown if you lead it, else your first lead
 * language when all are shown; null (no link) when you lead none of them. */
export function signoffLang(leads: string[], lang: string): string | null {
  if (lang) return leads.includes(lang) ? lang : null;
  return leads[0] ?? null;
}

/** "3 of 10 reviewed this session": decided here / (decided + still in the queue). */
export function sessionProgress(decided: number, left: number): { value: number; max: number; label: string } {
  const max = decided + left;
  return { value: decided, max: Math.max(max, 1), label: `${decided} of ${max} reviewed this session` };
}

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

/**
 * Native reviewer queue (M5-03, design: Native reviewer queue). The queue and first task are
 * server-rendered; deciding, picking and switching language happen here. After a decision the
 * queue reloads (the API leaves out tasks you've decided) and the next task opens.
 */
export function ReviewerDesk({
  queue: initialQueue,
  lang: initialLang,
  task: initialTask,
  voice,
  welcome = false,
  canManage = false,
  isAdmin = false,
  areas = {},
}: ReviewerDeskProps) {
  const [queue, setQueue] = useState(initialQueue);
  const [lang, setLang] = useState(initialLang);
  const [detail, setDetail] = useState<TaskDetail | null>(initialTask);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  const [focusTask, setFocusTask] = useState(false);
  const [decided, setDecided] = useState(0);
  const [kind, setKind] = useState<QueueKind>("");
  // M7-08: the recorder changed something → refetch "Your voice"; a withdrawal → reload the card.
  const [voiceTick, setVoiceTick] = useState(0);
  const [cardEpoch, setCardEpoch] = useState(0);
  const [showWelcome, setShowWelcome] = useState(welcome);
  const queueHeading = useRef<HTMLHeadingElement>(null);
  const languages = Object.keys(queue.languages);

  const open = async (id: string | null, focus = true) => {
    if (!id) {
      setDetail(null);
      return;
    }
    try {
      setDetail(await getTask(id));
      setFocusTask(focus);
    } catch (e) {
      setNotice({ tone: "error", text: failure(e) });
    }
  };

  /** Reload the queue (optionally for another language) and open `prefer`, else the top task. */
  const refresh = async (forLang: string, prefer: string | null = null, forKind: QueueKind = kind) => {
    const next = await getQueue(forLang || undefined, forKind);
    setQueue(next);
    const pick = next.tasks.find((t) => t.id === prefer)?.id ?? next.tasks[0]?.id ?? null;
    await open(pick);
  };

  const onDecide = async (body: DecisionIn) => {
    if (!detail || busy) return;
    setBusy(true);
    setNotice(null);
    try {
      const out = await decide(detail.task.id, body);
      setDecided((n) => n + 1);
      setNotice({ tone: "success", text: decisionMessage(body.decision, out) });
      await refresh(lang);
    } catch (e) {
      if (e instanceof ApiError && e.code === "already_decided") {
        setNotice({ tone: "info", text: "This one was already decided. Here's the latest queue." });
        await refresh(lang).catch(() => undefined);
      } else {
        setNotice({ tone: "error", text: failure(e) });
      }
    } finally {
      setBusy(false);
    }
  };

  const reload = async (nextLang: string, nextKind: QueueKind) => {
    setLang(nextLang);
    setKind(nextKind);
    setNotice(null);
    setBusy(true);
    try {
      await refresh(nextLang, null, nextKind);
    } catch (e) {
      setNotice({ tone: "error", text: failure(e) });
    } finally {
      setBusy(false);
    }
  };
  const switchLanguage = (next: string) => reload(next, kind);

  const left = queue.tasks.length;
  // R-10: the API says the real total; older replies only had the page (hence "50+").
  const waiting = queue.total ?? left;
  const leftLabel = `${waiting}${queue.total === undefined && left >= QUEUE_LIMIT ? "+" : ""} ${waiting === 1 ? "task" : "tasks"} left`;
  const progress = sessionProgress(decided, waiting);
  const leads = queue.leads ?? [];

  return (
    <div className={styles.page}>
      <header className={styles.top}>
        <div className={`${styles.container} ${styles.topInner}`}>
          <Logo size="sm" href="/learn" />
          <h1 className="visually-hidden">Review queue</h1>
          <span className={styles.role}>Reviewer</span>
          {myAreas(areas, lang) ? <span className={styles.muted}>{myAreas(areas, lang)}</span> : null}
          {languages.length > 0 ? (
            <div className={styles.langPick}>
              <label htmlFor="reviewer-lang" className="visually-hidden">
                Language
              </label>
              <select id="reviewer-lang" className={`tk-input ${styles.select}`} value={lang} disabled={busy} onChange={(e) => void switchLanguage(e.target.value)}>
                {languages.length > 1 ? <option value="">All my languages</option> : null}
                {languages.map((code) => (
                  <option key={code} value={code}>
                    {languageName(code)}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          <div className={styles.langPick}>
            <label htmlFor="reviewer-kind" className="visually-hidden">
              Show
            </label>
            <select id="reviewer-kind" className={`tk-input ${styles.select}`} value={kind} disabled={busy} onChange={(e) => void reload(lang, e.target.value as QueueKind)}>
              <option value="">All tasks</option>
              <option value="item">Lesson items</option>
              <option value="lexeme">Words</option>
            </select>
          </div>
          {/* R-10: the fast word review, with how many words wait for you. */}
          <Link className="tk-btn" href={lang ? `/reviewer/words?lang=${encodeURIComponent(lang)}` : "/reviewer/words"} data-words-waiting={queue.counts?.words}>
            {queue.counts ? `Review words (${queue.counts.words})` : "Review words"}
          </Link>
          {/* R-14: leads sign off a whole lesson on one screen (the page is lead-only too). */}
          {signoffLang(leads, lang) ? (
            <Link className="tk-btn" href={`/reviewer/lessons?lang=${encodeURIComponent(signoffLang(leads, lang)!)}`}>
              Sign off lessons
            </Link>
          ) : null}
          <Link className="tk-btn" href={lang ? `/reviewer/suggest?lang=${encodeURIComponent(lang)}` : "/reviewer/suggest"}>
            Suggest a word
          </Link>
          <Link className="tk-btn" href={lang ? `/reviewer/audio?lang=${encodeURIComponent(lang)}` : "/reviewer/audio"}>
            Needs audio
          </Link>
          {canManage ? (
            <Link className="tk-btn" href={lang ? `/reviewer/applications?lang=${encodeURIComponent(lang)}` : "/reviewer/applications"}>
              Applications
            </Link>
          ) : null}
          {isAdmin ? (
            <Link className="tk-btn" href="/admin">
              Admin
            </Link>
          ) : null}
          <div className={styles.left}>
            <p aria-live="polite">{leftLabel}</p>
            <ProgressBar className={styles.sessionBar} value={progress.value} max={progress.max} label={progress.label} />
          </div>
        </div>
      </header>

      <div className={`${styles.container} ${styles.columns}`}>
        <nav className={styles.queue} aria-labelledby="queue-title">
          <h2 id="queue-title" ref={queueHeading} tabIndex={-1} className={styles.queueTitle}>
            Queue
          </h2>
          {left === 0 ? (
            <p className={styles.muted}>Nothing waiting. Thank you!</p>
          ) : (
            <ol className={styles.queueList}>
              {queue.tasks.map((t) => {
                const current = detail?.task.id === t.id;
                const text = queueCardText(t);
                return (
                  <li key={t.id}>
                    <button
                      type="button"
                      className={styles.queueItem}
                      aria-current={current ? "true" : undefined}
                      disabled={busy}
                      data-task-id={t.id}
                      data-item-id={t.item_id ?? undefined}
                      data-lexeme-id={t.lexeme_id ?? undefined}
                      onClick={() => void open(t.id)}
                    >
                      <span className={styles.preview} lang={text.titleLang}>
                        {text.title}
                      </span>
                      <span className={styles.queueMeta}>{text.subtitle}</span>
                      <span className={styles.queueTags}>
                        {t.kind !== "new_content" && !isLexemeKind(t.kind) ? <Tag>{KIND_LABEL[t.kind]}</Tag> : null}
                        {lang === "" ? <Tag>{languageName(t.lang)}</Tag> : null}
                        {t.reports > 0 ? <Tag>{t.reports === 1 ? "1 report" : `${t.reports} reports`}</Tag> : null}
                        {t.priority > 0 ? <Tag>Priority {t.priority}</Tag> : null}
                        <Tag>
                          {t.approvals} of {t.approvals_needed} approvals
                        </Tag>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ol>
          )}
        </nav>

        <main id="main" className={styles.main}>
          {showWelcome ? (
            <WelcomeGuide
              onDone={() => {
                setShowWelcome(false);
                requestAnimationFrame(() => queueHeading.current?.focus());
              }}
            />
          ) : null}
          {notice ? <Banner tone={notice.tone}>{notice.text}</Banner> : null}
          {detail && isItemTask(detail) ? (
            <TaskCard
              key={`${detail.task.id}:${detail.item.revision}:${cardEpoch}`}
              detail={detail}
              busy={busy}
              focusOnMount={focusTask}
              lead={leads.includes(detail.task.lang)}
              onDecide={(body) => void onDecide(body)}
              onVoiceChange={() => setVoiceTick((n) => n + 1)}
            />
          ) : detail?.lexeme ? (
            <LexemeTaskCard
              key={`${detail.task.id}:${detail.lexeme.revision}:${cardEpoch}`}
              detail={{ ...detail, lexeme: detail.lexeme }}
              busy={busy}
              focusOnMount={focusTask}
              lead={leads.includes(detail.task.lang)}
              onDecide={(body) => void onDecide(body)}
              onVoiceChange={() => setVoiceTick((n) => n + 1)}
            />
          ) : (
            <p className={styles.empty}>{left === 0 ? "You're all caught up. New items and learner reports will show up here." : "Pick a task from the queue."}</p>
          )}
          <p className={styles.footnote}>Every decision is saved with your account and dialect, so the course can show who checked what.</p>
        </main>

        <aside className={styles.guide} aria-labelledby="guide-title">
          <h2 id="guide-title" className={styles.guideTitle}>
            Quick guide
          </h2>
          <ul>
            <li>Would a native speaker say it this way?</li>
            <li>Are ĩ and ũ in the right places?</li>
            <li>Tag your dialect if it differs from the standard.</li>
            <li>Not sure? Skip. Another reviewer will see it.</li>
            <li>Words: is the spelling right, and does the meaning match how people use it?</li>
          </ul>
          <h3 className={styles.sectionTitle}>Keys</h3>
          <dl className={styles.keys}>
            <div>
              <dt>
                <kbd>A</kbd>
              </dt>
              <dd>Approve</dd>
            </div>
            <div>
              <dt>
                <kbd>E</kbd>
              </dt>
              <dd>Save correction</dd>
            </div>
            <div>
              <dt>
                <kbd>R</kbd>
              </dt>
              <dd>Reject (pick a reason first)</dd>
            </div>
            <div>
              <dt>
                <kbd>S</kbd>
              </dt>
              <dd>Skip</dd>
            </div>
          </dl>
          <p className={styles.muted}>Keys don&apos;t work while you&apos;re typing in a field.</p>
          {voice ? (
            <VoiceConsentStatus
              initial={voice}
              refreshKey={voiceTick}
              onWithdrawn={() => {
                // The open card may show a recording that's gone now: fetch it again.
                const open = detail?.task.id;
                if (open)
                  void getTask(open)
                    .then((d) => {
                      setDetail(d);
                      setCardEpoch((n) => n + 1);
                    })
                    .catch(() => undefined);
              }}
            />
          ) : null}
        </aside>
      </div>
    </div>
  );
}

/**
 * P7: the first thing a newly invited reviewer sees (the invitation email's link opens
 * /reviewer?welcome=1). The four decisions and their keys, and the one rule that matters most.
 */
export function WelcomeGuide({ onDone }: { onDone: () => void }) {
  return (
    <section className={styles.welcome} aria-labelledby="welcome-title">
      <h2 id="welcome-title">Welcome to the reviewer desk</h2>
      <p>Thank you for helping. Learners only see what native speakers have approved. Each task is one lesson item or one word:</p>
      <ul>
        <li>
          <b>Approve</b> (<kbd>A</kbd>) when a native speaker would say it exactly this way, with the right spelling and meaning.
        </li>
        <li>
          <b>Correct</b> (<kbd>E</kbd>) when it&apos;s nearly right: fix it, then save your correction.
        </li>
        <li>
          <b>Reject</b> (<kbd>R</kbd>) when it&apos;s wrong. Pick a reason first.
        </li>
        <li>
          <b>Skip</b> (<kbd>S</kbd>) when you&apos;re not sure. Another reviewer will see it.
        </li>
      </ul>
      <p>
        <b>Never approve something you&apos;re unsure of.</b> Two approvals verify an item, and a lead reviewer&apos;s approval counts as two, so each
        one matters.
      </p>
      <Button onClick={onDone}>Got it</Button>
    </section>
  );
}
