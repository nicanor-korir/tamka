"use client";

import { AudioSourceLabel, Banner, Button, SpeakerButton, Tag } from "@tamka/ui";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { TrustInfo } from "@/components/trust/TrustInfo";
import { ApiError } from "@/lib/api/client";
import { langTag, languageName } from "@/lib/lesson/language";
import {
  NOTE_MAX,
  confirmText,
  isWaiting,
  missingReasons,
  outcomeText,
  resultText,
  signOff,
  signoffBody,
  type Choice,
  type SignoffItem,
  type SignoffLesson,
  type SignoffOut,
} from "@/lib/trust/signoff";
import { REJECT_REASONS, badgeStatus, type RejectReason } from "@/lib/trust/types";
import { ProposedItem, typeLabel } from "../ProposedItem";
import desk from "../reviewer.module.css";
import styles from "./lessons.module.css";

/** The desk's reject reasons, plus "Something else" (explain it in the note). */
const DROP_REASONS: Array<{ value: RejectReason; label: string }> = [...REJECT_REASONS, { value: "other", label: "Something else" }];

const TRUST_WORD: Record<string, string> = { verified: "Verified", pending_review: "Pending review", ai_generated: "AI-generated", rejected: "Rejected" };

type Stage = "edit" | "confirm" | "sending" | "done";

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again; nothing was saved.";

/**
 * The one-screen lesson sign-off (R-14). Every item is shown as learners will see it, with its words
 * and their trust, its clip and its badge. Each waiting item is kept unless the lead drops it (a
 * reason, optionally a note) or fixes it on the desk. "Approve lesson (N items)" asks to confirm
 * what will happen, then sends one request; the result is announced and shown per item.
 */
export function LessonSignoff({ lesson, backHref }: { lesson: SignoffLesson; backHref: string }) {
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const [stage, setStage] = useState<Stage>("edit");
  const [result, setResult] = useState<SignoffOut | null>(null);
  const [error, setError] = useState<{ text: string; stale: boolean } | null>(null);
  const [hint, setHint] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const confirmHeading = useRef<HTMLHeadingElement>(null);
  const resultHeading = useRef<HTMLHeadingElement>(null);
  const lang = lesson.lang;
  const tag = langTag(lang);
  const name = languageName(lang);
  const body = signoffBody(lesson, choices);
  const waitingCount = lesson.items.filter(isWaiting).length;
  const results = new Map((result?.results ?? []).map((r) => [r.item_id, r]));

  useEffect(() => {
    if (stage === "confirm") confirmHeading.current?.focus();
    if (stage === "done") resultHeading.current?.focus();
  }, [stage]);

  const setChoice = (id: string, choice: Choice) => {
    setHint(null);
    setChoices((c) => ({ ...c, [id]: choice }));
  };

  const review = () => {
    const missing = missingReasons(body);
    if (missing.length > 0) {
      const n = lesson.items.findIndex((i) => i.item.id === missing[0]);
      setHint(`Choose why you're dropping item ${n + 1} before approving the lesson.`);
      document.getElementById(`drop-${missing[0]}-reason-0`)?.focus();
      return;
    }
    setError(null);
    setStage("confirm");
  };

  const send = async () => {
    setStage("sending");
    setStatus("Signing off the lesson…");
    try {
      const out = await signOff(lesson.id, body);
      setResult(out);
      setStage("done");
      setStatus(resultText(out));
    } catch (e) {
      const stale = e instanceof ApiError && e.code === "stale_lesson";
      setError({ text: failure(e), stale });
      setStage("edit");
      setStatus(stale ? "This lesson changed since you opened it. Nothing was saved." : "The sign-off didn't go through. Nothing was saved.");
    }
  };

  const approveLabel =
    body.approve.length > 0
      ? `Approve lesson (${body.approve.length} ${body.approve.length === 1 ? "item" : "items"})`
      : `Reject ${body.reject.length} ${body.reject.length === 1 ? "item" : "items"}`;

  return (
    <>
      <ol className={styles.items} aria-label={`Items of lesson ${lesson.position}`}>
        {lesson.items.map((entry, n) => (
          <li key={entry.item.id}>
            <ItemCard
              entry={entry}
              index={n}
              total={lesson.items.length}
              lang={lang}
              tag={tag}
              name={name}
              choice={choices[entry.item.id] ?? { kind: "keep" }}
              onChoice={(c) => setChoice(entry.item.id, c)}
              locked={stage !== "edit"}
              outcome={results.has(entry.item.id) ? outcomeText(results.get(entry.item.id)!) : null}
            />
          </li>
        ))}
      </ol>

      <section className={styles.footer} aria-label="Sign off the lesson">
        <p role="status" aria-live="polite" className={styles.result} data-signoff-status>
          {status}
        </p>
        {error ? (
          <Banner tone="error">
            {error.text}{" "}
            {error.stale ? (
              <a className="tk-link" href={`/reviewer/lessons/${encodeURIComponent(lesson.id)}`}>
                Reload the lesson
              </a>
            ) : null}
          </Banner>
        ) : null}
        {hint ? <p className={desk.hint}>{hint}</p> : null}

        {stage === "done" && result ? (
          <div className={styles.confirm}>
            <h2 ref={resultHeading} tabIndex={-1}>
              Lesson signed
            </h2>
            <p>{resultText(result)}</p>
            <div className={desk.actions}>
              <Link className="tk-btn tk-btn-primary" href={`${backHref}&show=pending`}>
                Next lessons waiting
              </Link>
              <Link className="tk-btn" href={backHref}>
                All lessons
              </Link>
            </div>
          </div>
        ) : stage === "confirm" || stage === "sending" ? (
          <div className={styles.confirm} role="group" aria-labelledby="signoff-confirm-title">
            <h2 id="signoff-confirm-title" ref={confirmHeading} tabIndex={-1}>
              Sign off this lesson?
            </h2>
            <p data-signoff-summary>{confirmText(body)}</p>
            <div className={desk.actions}>
              <Button variant="primary" disabled={stage === "sending"} onClick={() => void send()}>
                {stage === "sending" ? "Signing off…" : "Yes, sign off"}
              </Button>
              <Button disabled={stage === "sending"} onClick={() => setStage("edit")}>
                Go back
              </Button>
            </div>
          </div>
        ) : waitingCount === 0 ? (
          <p className={desk.muted}>Nothing in this lesson waits for you: every item is decided, or waits for another reviewer.</p>
        ) : (
          <div className={desk.actions}>
            <Button variant="primary" onClick={review}>
              {approveLabel}
            </Button>
            <span className={desk.muted}>You&apos;ll see a summary before anything is saved.</span>
          </div>
        )}
      </section>
    </>
  );
}

interface ItemCardProps {
  entry: SignoffItem;
  index: number;
  total: number;
  lang: string;
  tag: string | undefined;
  name: string;
  choice: Choice;
  onChoice: (c: Choice) => void;
  locked: boolean;
  outcome: string | null;
}

function ItemCard({ entry, index, total, lang, tag, name, choice, onChoice, locked, outcome }: ItemCardProps) {
  const { item } = entry;
  const id = `item-${index + 1}`;
  const dropped = choice.kind === "drop";
  const waiting = isWaiting(entry);
  const deskHref = (taskId: string) => `/reviewer?lang=${encodeURIComponent(lang)}&task=${encodeURIComponent(taskId)}`;
  return (
    <article className={`${desk.task} ${dropped ? styles.dropped : ""}`} aria-labelledby={`${id}-title`} data-item-id={item.id}>
      <div className={styles.itemHead}>
        <h2 id={`${id}-title`} className={styles.itemTitle}>
          Item {index + 1} of {total}: {typeLabel(item.type)}
        </h2>
        <div className={desk.badges}>
          {entry.reports > 0 ? <Tag>{entry.reports === 1 ? "1 learner report" : `${entry.reports} learner reports`}</Tag> : null}
          {item.trust === "rejected" ? (
            <Tag>Rejected</Tag>
          ) : (
            <TrustInfo status={badgeStatus(item.trust)} origin={item.origin} checkedBy={item.checked_by} noReportNote="You're the lead: keep, drop or fix it below." />
          )}
        </div>
      </div>
      <p className={desk.meta}>
        <span className={desk.mono}>{item.id}</span> · revision {item.revision}
      </p>

      <ProposedItem
        item={item}
        lang={lang}
        audio={
          item.audio_url ? (
            <div className={desk.audioRow}>
              <ClipButton url={item.audio_url} text={item.prompt.text ?? item.answer.accepted?.[0] ?? item.id} source={item.audio_source ?? undefined} />
              {item.audio_source ? <AudioSourceLabel source={item.audio_source} /> : null}
            </div>
          ) : (
            <p className={desk.noAudio}>No audio.</p>
          )
        }
      />
      {item.explanation ? (
        <p className={desk.explanation}>
          <b>Explanation shown to learners:</b> {item.explanation}
        </p>
      ) : null}

      <div className={desk.section}>
        <h3 className={desk.sectionTitle}>Words in this item</h3>
        {entry.words.length > 0 ? (
          <ul className={styles.words}>
            {entry.words.map((w) => (
              <li key={w.id} data-word-trust={w.trust}>
                <b lang={tag}>{w.text}</b> <span>= {w.gloss_en}</span>
                <Tag>{TRUST_WORD[w.trust] ?? w.trust}</Tag>
                {w.trust !== "verified" && w.task_id ? (
                  <a className={`tk-link ${styles.wordLink}`} href={deskHref(w.task_id)}>
                    Review the word {w.text}
                  </a>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className={desk.muted}>No lexicon words linked.</p>
        )}
        {entry.words.some((w) => w.trust !== "verified") ? (
          <p className={desk.muted}>Learners see this item only once every word in it is verified.</p>
        ) : null}
      </div>

      {outcome ? (
        <p className={styles.state} data-item-outcome>
          {outcome}
        </p>
      ) : waiting ? (
        <>
          <fieldset className={styles.choices} disabled={locked}>
            <legend>Your decision on item {index + 1}</legend>
            <label className={styles.choice}>
              <input type="radio" name={`${id}-choice`} value="keep" checked={!dropped} onChange={() => onChoice({ kind: "keep" })} />
              Keep
            </label>
            <label className={styles.choice}>
              <input type="radio" name={`${id}-choice`} value="drop" checked={dropped} onChange={() => onChoice({ kind: "drop", reasons: [], note: "" })} />
              Drop
            </label>
            {entry.task_id ? (
              <a className={`tk-link ${styles.fixLink}`} href={deskHref(entry.task_id)}>
                Fix it on the desk
              </a>
            ) : null}
          </fieldset>
          {dropped ? (
            <DropForm itemId={item.id} index={index} choice={choice} onChoice={onChoice} locked={locked} />
          ) : null}
        </>
      ) : (
        <p className={styles.state}>
          {item.trust === "verified"
            ? "Verified: nothing to decide."
            : item.trust === "rejected"
              ? "Rejected: out of lessons."
              : entry.decided_by_you
                ? `You decided this before. It waits for another reviewer (${entry.approvals} of ${entry.approvals_needed} approvals).`
                : `Nothing to decide here. Learners see only verified items in ${name}.`}
        </p>
      )}
    </article>
  );
}

function DropForm({ itemId, index, choice, onChoice, locked }: { itemId: string; index: number; choice: Extract<Choice, { kind: "drop" }>; onChoice: (c: Choice) => void; locked: boolean }) {
  const base = `drop-${itemId}`;
  return (
    <div className={styles.dropForm}>
      <fieldset className={desk.fieldset} disabled={locked}>
        <legend className={desk.label}>Why drop item {index + 1}?</legend>
        <div className={desk.reasons}>
          {DROP_REASONS.map((r, i) => (
            <label key={r.value} className={desk.reason}>
              <input
                id={`${base}-reason-${i}`}
                type="checkbox"
                checked={choice.reasons.includes(r.value)}
                onChange={(e) =>
                  onChoice({ ...choice, reasons: e.target.checked ? [...choice.reasons, r.value] : choice.reasons.filter((x) => x !== r.value) })
                }
              />
              {r.label}
            </label>
          ))}
        </div>
      </fieldset>
      <div className={desk.field}>
        <label className={desk.label} htmlFor={`${base}-note`}>
          Note for other reviewers (optional)
        </label>
        <textarea
          id={`${base}-note`}
          className={`tk-input ${desk.textarea}`}
          maxLength={NOTE_MAX}
          rows={2}
          disabled={locked}
          value={choice.note}
          onChange={(e) => onChoice({ ...choice, note: e.target.value })}
        />
      </div>
    </div>
  );
}

function ClipButton({ url, text, source }: { url: string; text: string; source?: "native" | "synthetic" }) {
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
