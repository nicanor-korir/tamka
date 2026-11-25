"use client";

import { Button, Icon, ProgressBar, Tag, cx } from "@tamka/ui";
import { useEffect, useEffectEvent, useId, useRef, useState } from "react";
import { TrustInfo } from "@/components/trust/TrustInfo";
import { langTag, languageName } from "@/lib/lesson/language";
import { provenanceText } from "@/lib/trust/provenance";
import {
  MEANING_MAX,
  POS_LABEL,
  POS_VALUES,
  REGISTERS,
  WORD_MAX,
  badgeStatus,
  registerLabel,
  type DecisionIn,
  type LexemeCorrection,
  type Pos,
  type Register,
  type RejectReason,
  type ReviewLexeme,
  type TaskDetail,
} from "@/lib/trust/types";
import { WORD_REJECT_REASONS, isCandidate, wordReasonLabel } from "@/lib/trust/wordReasons";
import { topicLabel } from "@/lib/trust/words";
import { LongValue, isLongToken } from "./LongValue";
import { typeLabel } from "./ProposedItem";
import { DECISION_LABEL, KIND_LABEL, ListenCheck, Section, VoiceRecorder, formatDate, humanize, isTyping } from "./TaskCard";
import styles from "./reviewer.module.css";

/** The editable fields of a word, as the form holds them (strings; "" = none). */
export interface WordDraft {
  text: string;
  gloss_en: string;
  pos: Pos | "";
  dialect: string;
  register: Register;
  notes: string;
}

export const wordDraftFrom = (lx: ReviewLexeme): WordDraft => ({
  text: lx.text,
  gloss_en: lx.gloss_en,
  pos: (POS_VALUES as readonly string[]).includes(lx.pos ?? "") ? (lx.pos as Pos) : "",
  dialect: lx.dialect ?? "",
  register: (["neutral", "informal", "vulgar"].includes(lx.register) ? lx.register : "neutral") as Register,
  notes: lx.notes ?? "",
});

const tidy = (s: string): string => s.normalize("NFC").replace(/\s+/g, " ").trim();

/**
 * The correction to send: only fields that changed, NFC and trimmed. A new revision needs a change
 * to the word itself (text, meaning, part of speech, dialect or register); notes alone don't make
 * one (the API refuses them), so they only travel with such a change.
 */
export function wordCorrection(lx: ReviewLexeme, draft: WordDraft): { ok: true; correction: LexemeCorrection | null } | { ok: false; error: string } {
  const text = tidy(draft.text);
  const gloss = tidy(draft.gloss_en);
  if (!text) return { ok: false, error: "The word can't be empty." };
  if (!gloss) return { ok: false, error: "The meaning can't be empty." };
  const out: LexemeCorrection = {};
  if (text !== lx.text) out.text = text;
  if (gloss !== lx.gloss_en) out.gloss_en = gloss;
  if ((draft.pos || null) !== (lx.pos ?? null)) out.pos = draft.pos || null;
  const dialect = tidy(draft.dialect) || null;
  if (dialect !== (lx.dialect ?? null)) out.dialect = dialect;
  if (draft.register !== lx.register) out.register = draft.register;
  if (Object.keys(out).length === 0) return { ok: true, correction: null };
  const notes = tidy(draft.notes) || null;
  if (notes !== (lx.notes ? tidy(lx.notes) : null)) out.notes = notes;
  return { ok: true, correction: out };
}

export interface LexemeTaskCardProps {
  detail: TaskDetail & { lexeme: ReviewLexeme };
  busy: boolean;
  onDecide: (body: DecisionIn) => void;
  focusOnMount?: boolean;
  /** The reviewer leads this language: their approval counts as two (the server weights it). */
  lead?: boolean;
  /** The recorder gave consent, uploaded or deleted a recording (P2: words are recorded too). */
  onVoiceChange?: () => void;
}

/**
 * A word under review (M7-07): a pending lexeme from the course, or a word another reviewer
 * suggested. Same decisions, keys and rules as the item card: Approve (A), Save correction (E),
 * Reject with reasons (R), Skip (S). Learners only see the word once it's verified.
 */
export function LexemeTaskCard({ detail, busy, onDecide, focusOnMount = false, lead = false, onVoiceChange }: LexemeTaskCardProps) {
  const id = useId();
  const { task, lexeme: lx } = detail;
  const usedBy = detail.used_by ?? [];
  // R-10: the word's topic and a source's short form and variants (the queue's `word` facts).
  const word = task.word ?? null;
  // P3: a word an AI model proposed (the candidate-word queue), with its model, topic and batch.
  const candidate = isCandidate(detail.provenance) ? detail.provenance : null;
  const needsLead = lx.needs_lead === true || candidate?.needs_lead === true;
  const lang = task.lang;
  const name = languageName(lang);
  const tag = langTag(lang);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const editorRef = useRef<HTMLDivElement>(null);
  const [dialect, setDialect] = useState(detail.dialects.includes("standard") ? "standard" : (detail.dialects[0] ?? ""));
  const [draft, setDraft] = useState<WordDraft>(() => wordDraftFrom(lx));
  const [reasons, setReasons] = useState<RejectReason[]>([]);
  const [hint, setHint] = useState<string | null>(null);
  const [editorOpen, setEditorOpen] = useState(false);

  useEffect(() => {
    if (focusOnMount) headingRef.current?.focus();
  }, [focusOnMount]);

  const correction = wordCorrection(lx, draft);
  const changed = correction.ok && correction.correction !== null;
  // A new spelling sends the verified items that use the word back to review (owner, 2026-11-23).
  const respelled = correction.ok && correction.correction?.text !== undefined ? usedBy.filter((u) => u.trust === "verified").length : 0;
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
      setEditorOpen(true);
      setHint(correction.error);
      return;
    }
    if (!correction.correction) {
      setEditorOpen(true);
      setHint("Change the word, its meaning, part of speech, dialect or politeness first.");
      requestAnimationFrame(() => editorRef.current?.querySelector<HTMLElement>("input")?.focus());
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

  const set = <K extends keyof WordDraft>(key: K, value: WordDraft[K]) => {
    setHint(null);
    setDraft((d) => ({ ...d, [key]: value }));
  };

  return (
    <article className={styles.task} aria-labelledby={`${id}-title`} data-task-id={task.id} data-lexeme-id={lx.id}>
      <div className={styles.taskHead}>
        <h2 id={`${id}-title`} ref={headingRef} tabIndex={-1} className={styles.taskTitle}>
          Is this {name} word right?
        </h2>
        <div className={styles.badges}>
          <Tag>{KIND_LABEL[task.kind]}</Tag>
          <TrustInfo status={badgeStatus(lx.trust)} origin={lx.origin} checkedBy={lx.checked_by} noReportNote="You're the reviewer: approve, correct or reject it below." />
        </div>
      </div>

      <p className={styles.meta}>
        Lexicon word · <span className={styles.mono}>{lx.id}</span> · revision {lx.revision}
      </p>

      <div className={styles.proposed}>
        <div className={`${styles.pane} ${styles.targetPane}`}>
          <p className={styles.paneLabel}>{task.kind === "new_lexeme" ? `Suggested ${name} word` : `${name} word`}</p>
          <p className={styles.target} lang={tag}>
            {lx.text}
          </p>
        </div>
        <div className={styles.pane}>
          <p className={styles.paneLabel}>What it means</p>
          <p className={styles.source}>{lx.gloss_en}</p>
          {lx.gloss_sw ? (
            <p className={styles.muted}>
              Kiswahili: <span lang="sw">{lx.gloss_sw}</span>
            </p>
          ) : null}
        </div>
      </div>

      <dl className={styles.dl}>
        <div>
          <dt>Part of speech</dt>
          <dd>{lx.pos ? (POS_LABEL[lx.pos as Pos] ?? lx.pos) : "Not set"}</dd>
        </div>
        <div>
          <dt>Dialect</dt>
          <dd>{lx.dialect ? humanize(lx.dialect) : "Not set"}</dd>
        </div>
        <div>
          <dt>How polite</dt>
          <dd>{registerLabel(lx.register)}</dd>
        </div>
        {word ? (
          <div>
            <dt>Topic</dt>
            <dd>{topicLabel(word.topic)}</dd>
          </div>
        ) : null}
        {/* R-10 (owner): a published source's forms, as the source gives them (Hollis 1909). */}
        {word?.form_short ? (
          <div>
            <dt>Short form</dt>
            <dd lang={tag}>{word.form_short}</dd>
          </div>
        ) : null}
        {word?.variants && word.variants.length > 0 ? (
          <div>
            <dt>{word.variants.length === 1 ? "Variant" : "Variants"}</dt>
            <dd lang={tag}>{word.variants.join(", ")}</dd>
          </div>
        ) : null}
      </dl>

      {lx.notes ? (
        <p className={styles.explanation}>
          <b>Notes:</b> {lx.notes}
        </p>
      ) : null}

      {/* P2: words are recorded too; the recorder and listen check load on demand. */}
      {detail.voice?.needs_audio ? (
        <VoiceRecorder taskId={task.id} lang={lang} dialects={detail.dialects} voice={detail.voice} verified={lx.trust === "verified"} onChange={onVoiceChange} />
      ) : null}
      {detail.voice?.listen ? <ListenCheck clip={detail.voice.listen} text={detail.voice.text} lang={lang} /> : null}

      <Section title="Where it came from">
        <p data-provenance>
          {lx.suggested ? "Suggested by a reviewer in the app. " : ""}
          {candidate ? "Proposed by an AI model, which can invent words. " : ""}
          {provenanceText(lx.origin, lx.trust)}
        </p>
        {candidate ? (
          <dl className={styles.dl} data-candidate>
            <div>
              <dt>Model</dt>
              <dd className={styles.mono}>{candidate.model_revision ?? candidate.model ?? "Not recorded"}</dd>
            </div>
            <div>
              <dt>Topic</dt>
              <dd>{candidate.topic ? humanize(candidate.topic) : "Not recorded"}</dd>
            </div>
            <div>
              <dt>Model&apos;s confidence</dt>
              <dd>{typeof candidate.confidence === "number" ? `${Math.round(candidate.confidence * 100)}%` : "Not given"}</dd>
            </div>
            <div>
              <dt>Batch</dt>
              <dd className={styles.mono}>{candidate.run_id ? isLongToken(candidate.run_id) ? <LongValue value={candidate.run_id} label="Batch" /> : candidate.run_id : "Not recorded"}</dd>
            </div>
          </dl>
        ) : null}
        {needsLead ? (
          <p className={styles.muted} data-needs-lead>
            {lead
              ? `Only a lead reviewer's approval can verify an AI-proposed ${name} word. You're a lead for ${name}.`
              : `An AI-proposed ${name} word also needs a lead reviewer's approval before learners see it.`}
          </p>
        ) : null}
        <span className={styles.tags}>
          {lx.sources.map((s) => (
            <Tag key={s}>Source: {s}</Tag>
          ))}
        </span>
      </Section>

      <Section title={usedBy.length > 0 ? `Used in ${usedBy.length === 1 ? "1 lesson item" : `${usedBy.length} lesson items`}` : "Used in lessons"}>
        {usedBy.length > 0 ? (
          <>
            <ul className={styles.list}>
              {usedBy.map((u) => (
                <li key={u.id}>
                  {u.preview} <span className={styles.muted}>· {typeLabel(u.type)} · </span>
                  <span className={styles.mono}>{u.id}</span>
                </li>
              ))}
            </ul>
            <p className={styles.muted}>Learners don&apos;t get these items until this word is verified.</p>
          </>
        ) : (
          <p className={styles.muted}>No lesson uses this word yet.</p>
        )}
      </Section>

      {detail.history.length > 0 ? (
        <Section title="History">
          <ul className={styles.list}>
            {detail.history.map((h, i) => (
              <li key={`${h.created_at}-${i}`}>
                {h.reviewer === "you" ? "You" : "Another reviewer"} {DECISION_LABEL[h.decision] ?? h.decision}
                {h.item_revision ? ` revision ${h.item_revision}` : ""}
                {h.dialect ? ` (${h.dialect})` : ""}
                {h.reasons.length > 0 ? `: ${h.reasons.map(wordReasonLabel).join(", ")}` : ""}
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
          {task.approvals_needed === 1 ? "approval (owner-seeded words need one)" : "approvals needed to verify"}
        </p>
        <ProgressBar value={task.approvals} max={Math.max(task.approvals_needed, 1)} label={`Approvals: ${task.approvals} of ${task.approvals_needed}`} />
      </div>

      {/* Enter in a field never decides anything: decisions are the buttons and A/E/R/S only. */}
      <form className={styles.form} onSubmit={(e) => e.preventDefault()}>
        <div className={styles.formRow}>
          <div className={styles.field}>
            <label htmlFor={`${id}-dialect`} className={styles.label}>
              Your dialect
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
              <span aria-hidden="true">+</span> Correct the word
            </button>
          </div>
        </div>

        <div ref={editorRef} id={`${id}-editor`} role="group" aria-labelledby={`${id}-correction-label`} className={styles.editor} hidden={!editorOpen}>
          <div className={styles.editorBody}>
            <div className={styles.formRow}>
              <div className={styles.field}>
                <label htmlFor={`${id}-text`} className={styles.label}>
                  Word or phrase
                </label>
                <input id={`${id}-text`} className="tk-input" lang={tag} maxLength={WORD_MAX} value={draft.text} onChange={(e) => set("text", e.target.value)} />
              </div>
              <div className={styles.field}>
                <label htmlFor={`${id}-gloss`} className={styles.label}>
                  What it means (English)
                </label>
                <input id={`${id}-gloss`} className="tk-input" maxLength={MEANING_MAX} value={draft.gloss_en} onChange={(e) => set("gloss_en", e.target.value)} />
              </div>
            </div>
            <div className={styles.formRow}>
              <div className={styles.field}>
                <label htmlFor={`${id}-pos`} className={styles.label}>
                  Part of speech
                </label>
                <select id={`${id}-pos`} className={cx("tk-input", styles.select)} value={draft.pos} onChange={(e) => set("pos", e.target.value as Pos | "")}>
                  <option value="">Not set</option>
                  {POS_VALUES.map((p) => (
                    <option key={p} value={p}>
                      {POS_LABEL[p]}
                    </option>
                  ))}
                </select>
              </div>
              <div className={styles.field}>
                <label htmlFor={`${id}-word-dialect`} className={styles.label}>
                  Dialect of the word
                </label>
                <input id={`${id}-word-dialect`} className="tk-input" maxLength={32} value={draft.dialect} onChange={(e) => set("dialect", e.target.value)} />
              </div>
            </div>
            <fieldset className={styles.fieldset}>
              <legend className={styles.label}>How polite is it?</legend>
              <div className={styles.reasons}>
                {REGISTERS.map((r) => (
                  <label key={r.value} className={styles.reason}>
                    <input type="radio" name={`${id}-register`} value={r.value} checked={draft.register === r.value} onChange={() => set("register", r.value)} />
                    <span>{r.label}</span>
                  </label>
                ))}
              </div>
            </fieldset>
            <div className={styles.field}>
              <label htmlFor={`${id}-notes`} className={styles.label}>
                Notes for reviewers
              </label>
              <textarea id={`${id}-notes`} className={cx("tk-input", styles.textarea)} rows={2} maxLength={500} value={draft.notes} onChange={(e) => set("notes", e.target.value)} />
            </div>
            {changed ? <p className={styles.muted}>Saving makes a new revision. It counts as your approval; another reviewer checks it next.</p> : null}
            {respelled > 0 ? (
              <p className={styles.muted} data-respell-note>
                The spelling changes, so {respelled === 1 ? "the verified lesson item" : `the ${respelled} verified lesson items`} that use this word go back
                to review.
              </p>
            ) : null}
          </div>
        </div>

        <fieldset className={styles.fieldset}>
          <legend className={styles.label}>If rejecting, why?</legend>
          <div className={styles.reasons}>
            {WORD_REJECT_REASONS.map((r, i) => (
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
