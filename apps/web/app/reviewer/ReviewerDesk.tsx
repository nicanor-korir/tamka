"use client";

import { Banner, Tag, type BannerTone } from "@tamka/ui";
import { useState } from "react";
import { Logo } from "@/components/Logo";
import { ApiError } from "@/lib/api/client";
import { langTag, languageName } from "@/lib/lesson/language";
import { QUEUE_LIMIT, decide, getQueue, getTask } from "@/lib/trust/api";
import type { DecisionIn, DecisionOut, Queue, TaskDetail } from "@/lib/trust/types";
import { typeLabel } from "./ProposedItem";
import { KIND_LABEL, TaskCard } from "./TaskCard";
import styles from "./reviewer.module.css";

export interface ReviewerDeskProps {
  queue: Queue;
  /** "" = all the reviewer's languages. */
  lang: string;
  task: TaskDetail | null;
}

type Notice = { tone: BannerTone; text: string } | null;

/** What happened, in words (docs/05 → Trust loop → Decision rules). */
export function decisionMessage(decision: DecisionIn["decision"], out: DecisionOut): string {
  const left = Math.max(out.approvals_needed - out.approvals, 0);
  switch (decision) {
    case "approve":
      return out.item_trust === "verified"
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

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

/**
 * Native reviewer queue (M5-03, design: Native reviewer queue). The queue and first task are
 * server-rendered; deciding, picking and switching language happen here. After a decision the
 * queue reloads (the API leaves out tasks you've decided) and the next task opens.
 */
export function ReviewerDesk({ queue: initialQueue, lang: initialLang, task: initialTask }: ReviewerDeskProps) {
  const [queue, setQueue] = useState(initialQueue);
  const [lang, setLang] = useState(initialLang);
  const [detail, setDetail] = useState<TaskDetail | null>(initialTask);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  const [focusTask, setFocusTask] = useState(false);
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
  const refresh = async (forLang: string, prefer: string | null = null) => {
    const next = await getQueue(forLang || undefined);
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

  const switchLanguage = async (next: string) => {
    setLang(next);
    setNotice(null);
    setBusy(true);
    try {
      await refresh(next);
    } catch (e) {
      setNotice({ tone: "error", text: failure(e) });
    } finally {
      setBusy(false);
    }
  };

  const left = queue.tasks.length;
  const leftLabel = `${left}${left >= QUEUE_LIMIT ? "+" : ""} ${left === 1 ? "task" : "tasks"} left`;

  return (
    <div className={styles.page}>
      <header className={styles.top}>
        <Logo size="sm" href="/learn" />
        <h1 className="visually-hidden">Review queue</h1>
        <span className={styles.role}>Reviewer</span>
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
        <p className={styles.left} aria-live="polite">
          {leftLabel}
        </p>
      </header>

      <div className={styles.columns}>
        <nav className={styles.queue} aria-labelledby="queue-title">
          <h2 id="queue-title" className={styles.queueTitle}>
            Queue
          </h2>
          {left === 0 ? (
            <p className={styles.muted}>Nothing waiting. Thank you!</p>
          ) : (
            <ol className={styles.queueList}>
              {queue.tasks.map((t) => {
                const current = detail?.task.id === t.id;
                return (
                  <li key={t.id}>
                    <button
                      type="button"
                      className={styles.queueItem}
                      aria-current={current ? "true" : undefined}
                      disabled={busy}
                      data-task-id={t.id}
                      data-item-id={t.item_id ?? undefined}
                      onClick={() => void open(t.id)}
                    >
                      <span className={styles.preview} lang={langTag(t.lang)}>
                        {t.preview}
                      </span>
                      <span className={styles.queueMeta}>
                        {typeLabel(t.item_type)} · {KIND_LABEL[t.kind]}
                        {lang === "" ? ` · ${languageName(t.lang)}` : ""}
                      </span>
                      <span className={styles.queueTags}>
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

        <main className={styles.main}>
          {notice ? <Banner tone={notice.tone}>{notice.text}</Banner> : null}
          {detail ? (
            <TaskCard
              key={`${detail.task.id}:${detail.item.revision}`}
              detail={detail}
              busy={busy}
              focusOnMount={focusTask}
              onDecide={(body) => void onDecide(body)}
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
        </aside>
      </div>
    </div>
  );
}
