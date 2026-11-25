"use client";

import { AudioSourceLabel, Button, Icon, ProgressBar, SpeakerButton, Tag, cx } from "@tamka/ui";
import dynamic from "next/dynamic";
import { useEffect, useEffectEvent, useId, useRef, useState, type ReactNode } from "react";
import { TrustInfo } from "@/components/trust/TrustInfo";
import { langTag, languageName } from "@/lib/lesson/language";
import { correctionFrom, draftFrom, editsAnswer, type Draft } from "@/lib/trust/correction";
import { provenanceText, type Origin } from "@/lib/trust/provenance";
import { REJECT_REASONS, badgeStatus, reasonLabel, type DecisionIn, type ItemTaskDetail, type RejectReason, type TaskKind } from "@/lib/trust/types";
import { LongValue, isLongToken } from "./LongValue";
import { ProposedItem, typeLabel } from "./ProposedItem";
import styles from "./reviewer.module.css";

/** The recorder (M7-08) is loaded only when an item card that needs audio is shown. */
export const VoiceRecorder = dynamic(() => import("./voice/VoiceRecorder").then((m) => m.VoiceRecorder), {
  ssr: false,
  loading: () => <p className={styles.muted}>Loading the recorder…</p>,
});

/** The listen check of a synthetic draft (P2), loaded only when a card has one. */
export const ListenCheck = dynamic(() => import("./voice/ListenCheck").then((m) => m.ListenCheck), {
  ssr: false,
  loading: () => <p className={styles.muted}>Loading the listen check…</p>,
});

export const KIND_LABEL: Record<TaskKind, string> = {
  new_content: "New content",
  learner_report: "Learner report",
  revision: "Revision",
  lexeme: "Word",
  new_lexeme: "Suggested word",
};

export const DECISION_LABEL: Record<string, string> = { approve: "approved", edit: "corrected", reject: "rejected", skip: "skipped", revoke: "sent back to review" };

export const humanize = (key: string): string => {
  const s = key.replace(/[_-]+/g, " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
};

export const formatDate = (iso: string): string => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toISOString().slice(0, 10);
};

/** Shortcuts never fire while the reviewer is typing (text fields, selects, editable regions). */
export function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;
  if (target.closest("textarea, select, [contenteditable='true']")) return true;
  const input = target.closest("input");
  return input != null && !["checkbox", "radio", "button", "submit", "reset"].includes(input.type);
}

export interface TaskCardProps {
  detail: ItemTaskDetail;
  busy: boolean;
  onDecide: (body: DecisionIn) => void;
  /** Move focus to the card's heading when it appears (after a decision or picking a task). */
  focusOnMount?: boolean;
  /** The reviewer leads this language: their approval counts as two (the server weights it). */
  lead?: boolean;
  /** The recorder gave consent, uploaded or deleted a recording (M7-08). */
  onVoiceChange?: () => void;
}

/**
 * One review task (design: Native reviewer queue → task card). The reviewer approves (A), saves a
 * correction (E), rejects with reasons (R) or skips (S). The card is keyed per task revision, so
 * its form starts fresh on every task.
 */
export function TaskCard({ detail, busy, onDecide, focusOnMount = false, lead = false, onVoiceChange }: TaskCardProps) {
  const id = useId();
  const { task, item } = detail;
  const lang = task.lang;
  const name = languageName(lang);
  const tag = langTag(lang);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [dialect, setDialect] = useState(detail.dialects.includes("standard") ? "standard" : (detail.dialects[0] ?? ""));
  const [draft, setDraft] = useState<Draft>(() => draftFrom(item));
  const [reasons, setReasons] = useState<RejectReason[]>([]);
  const [hint, setHint] = useState<string | null>(null);
  const [editorOpen, setEditorOpen] = useState(false);
  const editorRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (focusOnMount) headingRef.current?.focus();
  }, [focusOnMount]);

  const correction = correctionFrom(item, draft);
  const changed = correction.ok && correction.correction !== null;
  const answerKind = editsAnswer(item.type);
  const base = { dialect: dialect || undefined, reasons: [] as RejectReason[] };

  const approve = () => onDecide({ decision: "approve", ...base });
  const skip = () => onDecide({ decision: "skip", ...base });
  const reject = () => {
    if (reasons.length === 0) {
      setHint("Choose at least one reason before rejecting.");
      document.getElementById(`${id}-reason-0`)?.focus();
      return;
    }
    onDecide({ decision: "reject", ...base, reasons });
  };
  const saveCorrection = () => {
    if (!correction.ok) {
      setHint(correction.error);
      return;
    }
    if (!correction.correction) {
      setEditorOpen(true);
      setHint("Change something in “Your correction” first.");
      requestAnimationFrame(() => editorRef.current?.querySelector<HTMLElement>("textarea, input")?.focus());
      return;
    }
    onDecide({ decision: "edit", ...base, correction: correction.correction });
  };

  const onKey = useEffectEvent((e: KeyboardEvent) => {
    if (busy || e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || isTyping(e.target)) return;
    const k = e.key.toLowerCase();
    const action = k === "a" ? approve : k === "e" ? saveCorrection : k === "r" ? reject : k === "s" ? skip : null;
    if (!action) return;
    e.preventDefault();
    action();
  });
  useEffect(() => {
    const handler = (e: KeyboardEvent) => onKey(e);
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  const setOption = (i: number, value: string) => setDraft((d) => ({ ...d, options: d.options.map((o, j) => (j === i ? value : o)) }));

  return (
    <article className={styles.task} aria-labelledby={`${id}-title`} data-task-id={task.id} data-item-id={item.id}>
      <div className={styles.taskHead}>
        <h2 id={`${id}-title`} ref={headingRef} tabIndex={-1} className={styles.taskTitle}>
          Is this natural {name}?
        </h2>
        <div className={styles.badges}>
          <Tag>{KIND_LABEL[task.kind]}</Tag>
          <TrustInfo status={badgeStatus(item.trust)} origin={item.origin} checkedBy={item.checked_by} noReportNote="You're the reviewer: approve, correct or reject it below." />
        </div>
      </div>

      <p className={styles.meta}>
        {typeLabel(item.type)} · <span className={styles.mono}>{item.id}</span> · revision {item.revision}
      </p>

      <ProposedItem
        item={item}
        lang={lang}
        audio={
          item.audio_url ? (
            <div className={styles.audioRow}>
              <AudioButton url={item.audio_url} text={item.prompt.text ?? item.answer.accepted?.[0] ?? item.id} source={item.audio_source ?? undefined} />
              {item.audio_source ? <AudioSourceLabel source={item.audio_source} /> : null}
            </div>
          ) : (
            <p className={styles.noAudio}>No audio yet.</p>
          )
        }
      />

      {detail.voice?.needs_audio ? (
        <VoiceRecorder taskId={task.id} lang={lang} dialects={detail.dialects} voice={detail.voice} verified={item.trust === "verified"} onChange={onVoiceChange} />
      ) : null}
      {detail.voice?.listen ? <ListenCheck clip={detail.voice.listen} text={detail.voice.text} lang={lang} /> : null}

      {item.explanation ? (
        <p className={styles.explanation}>
          <b>Explanation shown to learners:</b> {item.explanation}
        </p>
      ) : null}

      <Section title="Words in this item">
        {detail.lexemes.length > 0 ? (
          <ul className={styles.lexemes}>
            {detail.lexemes.map((lx) => (
              <li key={lx.id}>
                <b lang={tag}>{lx.text}</b> <span>= {lx.gloss_en}</span>
                <span className={styles.lexemeOrigin}>{provenanceText(lx.origin, lx.trust)}</span>
                <span className={styles.tags}>
                  {lx.dialect ? <Tag>{lx.dialect}</Tag> : null}
                  {lx.sources.map((s) => (
                    <Tag key={s}>Source: {s}</Tag>
                  ))}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className={styles.muted}>No lexicon words linked.</p>
        )}
      </Section>

      <Section title="Where it came from">
        <Provenance origin={item.origin} trust={item.trust} provenance={detail.provenance} />
      </Section>

      <Section title="Automatic checks">
        <Checks checks={detail.checks} langName={name} />
        {detail.provenance.needs_lead === true ? (
          <p className={styles.muted} data-needs-lead>
            {lead
              ? "No back-translation was possible, so only a lead reviewer's approval can verify this draft. You're a lead for " + name + "."
              : "No back-translation was possible, so this draft also needs a lead reviewer's approval before learners see it."}
          </p>
        ) : null}
      </Section>

      {detail.reports.length > 0 ? (
        <Section title={`Learner reports (${detail.reports.length})`}>
          <ul className={styles.list}>
            {detail.reports.map((r, i) => (
              <li key={`${r.created_at}-${i}`}>
                <b>{reasonLabel(r.reason)}</b> <span className={styles.muted}>· {formatDate(r.created_at)}</span>
                {r.details ? <p className={styles.quote}>“{r.details}”</p> : null}
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      {detail.history.length > 0 ? (
        <Section title="History">
          <ul className={styles.list}>
            {detail.history.map((h, i) => (
              <li key={`${h.created_at}-${i}`}>
                {h.reviewer === "you" ? "You" : "Another reviewer"} {DECISION_LABEL[h.decision] ?? h.decision}
                {h.item_revision ? ` revision ${h.item_revision}` : ""}
                {h.dialect ? ` (${h.dialect})` : ""}
                {h.reasons.length > 0 ? `: ${h.reasons.map(reasonLabel).join(", ")}` : ""}
                <span className={styles.muted}> · {formatDate(h.created_at)}</span>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      <div className={styles.approvals}>
        <p>
          <b>
            {task.approvals} of {task.approvals_needed}
          </b>{" "}
          {task.approvals_needed === 1 ? "approval (owner-seeded content needs one)" : "approvals needed to verify"}
        </p>
        <ProgressBar value={task.approvals} max={Math.max(task.approvals_needed, 1)} label={`Approvals: ${task.approvals} of ${task.approvals_needed}`} />
      </div>

      {/* Enter in a field never decides anything: decisions are the buttons and A/E/R/S only. */}
      <form className={styles.form} onSubmit={(e) => e.preventDefault()}>
        <div className={styles.formRow}>
          <div className={styles.field}>
            <label htmlFor={`${id}-dialect`} className={styles.label}>
              Dialect
            </label>
            <select id={`${id}-dialect`} className={cx("tk-input", styles.select)} value={dialect} onChange={(e) => setDialect(e.target.value)}>
              {detail.dialects.map((d) => (
                <option key={d} value={d}>
                  {humanize(d)} {name}
                </option>
              ))}
            </select>
          </div>
          <div className={styles.field}>
            <span id={`${id}-correction-label`} className={styles.label}>
              Your correction (optional)
            </span>
            <button
              type="button"
              className={cx("tk-btn", styles.addCorrection)}
              aria-expanded={editorOpen}
              aria-controls={`${id}-editor`}
              onClick={() => setEditorOpen((o) => !o)}
            >
              <span aria-hidden="true">+</span> Add a correction
            </button>
          </div>
        </div>

        <div
          ref={editorRef}
          id={`${id}-editor`}
          role="group"
          aria-labelledby={`${id}-correction-label`}
          className={styles.editor}
          hidden={!editorOpen}
        >
          <div className={styles.editorBody}>
            {answerKind === "options" ? (
              <fieldset className={styles.fieldset}>
                <legend className={styles.label}>Options and the correct answer</legend>
                {draft.options.map((o, i) => (
                  <div key={i} className={styles.optionEdit}>
                    <label className={styles.visuallyHidden} htmlFor={`${id}-opt-${i}`}>
                      Option {i + 1}
                    </label>
                    <input
                      id={`${id}-opt-${i}`}
                      className="tk-input"
                      lang={item.type === "choose_target" ? tag : undefined}
                      value={o}
                      onChange={(e) => setOption(i, e.target.value)}
                    />
                    <label className={styles.correctPick}>
                      <input
                        type="radio"
                        name={`${id}-correct`}
                        aria-label={`Correct answer: option ${i + 1}`}
                        checked={draft.correct === i}
                        onChange={() => setDraft((d) => ({ ...d, correct: i }))}
                      />
                      <span aria-hidden="true">Correct</span>
                    </label>
                  </div>
                ))}
              </fieldset>
            ) : answerKind === "accepted" ? (
              <div className={styles.field}>
                <label htmlFor={`${id}-accepted`} className={styles.label}>
                  Accepted answers, one per line
                </label>
                <textarea
                  id={`${id}-accepted`}
                  className={cx("tk-input", styles.textarea)}
                  lang={tag}
                  rows={3}
                  value={draft.accepted}
                  onChange={(e) => setDraft((d) => ({ ...d, accepted: e.target.value }))}
                />
              </div>
            ) : (
              <p className={styles.muted}>Pairs can&apos;t be edited here yet. Reject with a reason, or fix the explanation.</p>
            )}
            <div className={styles.field}>
              <label htmlFor={`${id}-explanation`} className={styles.label}>
                Explanation for learners
              </label>
              <textarea
                id={`${id}-explanation`}
                className={cx("tk-input", styles.textarea)}
                rows={2}
                value={draft.explanation}
                placeholder="Type a better explanation"
                onChange={(e) => setDraft((d) => ({ ...d, explanation: e.target.value }))}
              />
            </div>
            {changed ? <p className={styles.muted}>Saving makes a new revision. It counts as your approval; another reviewer checks it next.</p> : null}
          </div>
        </div>

        <fieldset className={styles.fieldset}>
          <legend className={styles.label}>If rejecting, why?</legend>
          <div className={styles.reasons}>
            {REJECT_REASONS.map((r, i) => (
              <label key={r.value} className={styles.reason}>
                <input
                  id={`${id}-reason-${i}`}
                  type="checkbox"
                  checked={reasons.includes(r.value)}
                  onChange={(e) => {
                    setHint(null);
                    setReasons((rs) => (e.target.checked ? [...rs, r.value] : rs.filter((x) => x !== r.value)));
                  }}
                />
                <span>{r.label}</span>
              </label>
            ))}
          </div>
        </fieldset>

        {hint ? (
          <p className={styles.hint} role="alert">
            {hint}
          </p>
        ) : null}

        {lead ? (
          <p id={`${id}-lead`} className={styles.leadNote}>
            <Icon name="shield-check" />
            Lead reviewer: your approval counts as two.
          </p>
        ) : null}

        <div className={styles.actions}>
          <Button variant="primary" disabled={busy} aria-keyshortcuts="A" aria-describedby={lead ? `${id}-lead` : undefined} onClick={approve}>
            <Icon name="check" />
            Approve <kbd aria-hidden="true">A</kbd>
          </Button>
          <Button disabled={busy || !changed} aria-keyshortcuts="E" onClick={saveCorrection}>
            Save correction <kbd aria-hidden="true">E</kbd>
          </Button>
          <Button className={styles.reject} disabled={busy || reasons.length === 0} aria-keyshortcuts="R" onClick={reject}>
            Reject <kbd aria-hidden="true">R</kbd>
          </Button>
          <Button variant="ghost" className={styles.skip} disabled={busy} aria-keyshortcuts="S" onClick={skip}>
            Not sure, skip <kbd aria-hidden="true">S</kbd>
          </Button>
        </div>
      </form>
    </article>
  );
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className={styles.section}>
      <h3 className={styles.sectionTitle}>{title}</h3>
      {children}
    </section>
  );
}

function AudioButton({ url, text, source }: { url: string; text: string; source?: "native" | "synthetic" }) {
  const ref = useRef<HTMLAudioElement | null>(null);
  useEffect(() => () => ref.current?.pause(), []);
  return (
    <SpeakerButton
      text={text}
      source={source}
      onClick={() => {
        try {
          const audio = (ref.current ??= new Audio());
          if (audio.src !== url) audio.src = url;
          audio.currentTime = 0;
          void audio.play()?.catch(() => undefined);
        } catch {
          // Unsupported clip.
        }
      }}
    />
  );
}

/** The one provenance sentence (lib/trust/provenance.ts), then any recorded details. */
function Provenance({ origin, trust, provenance }: { origin: Origin | undefined; trust: string; provenance: Record<string, unknown> }) {
  const entries = Object.entries(provenance).filter(([k, v]) => k !== "checks" && k !== "needs_lead" && v != null && typeof v !== "object");
  return (
    <>
      <p data-provenance>{provenanceText(origin, trust)}</p>
      {entries.length > 0 ? (
        <dl className={styles.dl}>
          {entries.map(([k, v]) => (
            <div key={k}>
              <dt>{humanize(k)}</dt>
              {/* A sha256 or a run id: truncated with Copy, so it never runs past the card (R-10). */}
              <dd>{isLongToken(String(v)) ? <LongValue value={String(v)} label={humanize(k)} /> : String(v)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
    </>
  );
}

/** `checks` values: booleans are Passed/Failed (icon + word), anything else is shown as text. */
export function Checks({ checks, langName }: { checks: Record<string, unknown>; langName?: string }) {
  const entries = Object.entries(checks);
  if (entries.length === 0) return <p className={styles.muted}>No automatic checks recorded.</p>;
  return (
    <ul className={styles.checks}>
      {entries.map(([k, v]) => {
        if (k === "back_translation" && typeof v === "object" && v !== null && (v as { status?: unknown }).status === "unavailable") {
          // Not passed and not failed: there's no second system for this language (owner 2026-11-23).
          return (
            <li key={k} className={styles.check} data-tone="info">
              <Icon name="info" />
              Back-translation: unavailable{langName ? ` for ${langName}` : ""}
            </li>
          );
        }
        const passed = v === true || (typeof v === "object" && v !== null && (v as { passed?: unknown }).passed === true);
        const failed = v === false || (typeof v === "object" && v !== null && (v as { passed?: unknown }).passed === false);
        const tone = passed ? "pass" : failed ? "fail" : "info";
        const detail = typeof v === "object" && v !== null ? JSON.stringify(v) : typeof v === "boolean" ? null : String(v);
        return (
          <li key={k} className={styles.check} data-tone={tone}>
            <Icon name={passed ? "check" : failed ? "x" : "info"} />
            {humanize(k)}: {passed ? "passed" : failed ? "failed" : detail}
            {detail && (passed || failed) ? <span className={styles.checkDetail}> {detail}</span> : null}
          </li>
        );
      })}
    </ul>
  );
}
