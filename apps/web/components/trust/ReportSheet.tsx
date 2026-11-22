"use client";

import { Banner, Button, TrustBadge } from "@tamka/ui";
import { useId, useState, type FormEvent, type RefObject } from "react";
import { ApiError } from "@/lib/api/client";
import { languageName } from "@/lib/lesson/language";
import { nfc } from "@/lib/lesson/text";
import { postReport } from "@/lib/trust/api";
import { REPORT_DETAILS_MAX, REPORT_REASONS, type ReportReason, type ReportTarget } from "@/lib/trust/types";
import { Sheet } from "./Sheet";
import styles from "./trust.module.css";

type Phase = { kind: "editing"; error: string | null } | { kind: "sending" } | { kind: "sent" } | { kind: "limited"; message: string };

/**
 * "Report a problem" (M5-04, design: State — report a problem sheet). POST /reports with the CSRF
 * header; the report lands at the top of the reviewer queue and the learner gets an in-app note
 * when it's resolved. Closing it leaves the lesson exactly where it was.
 */
export function ReportSheet({ target, onClose, returnFocus }: { target: ReportTarget; onClose: () => void; returnFocus?: RefObject<HTMLElement | null> }) {
  const id = useId();
  const [reason, setReason] = useState<ReportReason | null>(null);
  const [details, setDetails] = useState("");
  const [phase, setPhase] = useState<Phase>({ kind: "editing", error: null });
  const titleId = `${id}-title`;
  const detailsId = `${id}-details`;
  const counterId = `${id}-counter`;
  const errorId = `${id}-error`;
  const language = languageName(target.lang);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (phase.kind === "sending") return;
    if (!reason) {
      setPhase({ kind: "editing", error: "Choose what's wrong first." });
      document.getElementById(`${id}-reason-0`)?.focus();
      return;
    }
    setPhase({ kind: "sending" });
    const text = nfc(details.trim());
    try {
      await postReport({ item_id: target.itemId, reason, ...(text ? { details: text } : {}) });
      setPhase({ kind: "sent" });
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setPhase({ kind: "limited", message: "You've sent a lot of reports today. Thank you! You can send more tomorrow." });
      } else {
        setPhase({
          kind: "editing",
          error: err instanceof ApiError && err.status < 500 ? err.message : "We couldn't send your report. Check your connection and try again.",
        });
      }
    }
  };

  const done = phase.kind === "sent" || phase.kind === "limited";

  return (
    <Sheet labelledBy={titleId} onClose={onClose} returnFocus={returnFocus}>
      <h2 id={titleId} className={styles.title}>
        Report a problem
      </h2>
      <div className={styles.itemCard}>
        <span className={styles.itemText} lang={target.textLang}>
          {target.text}
        </span>
        {target.gloss ? <span className={styles.itemGloss}>= {target.gloss}</span> : null}
        <TrustBadge status={target.trust} />
      </div>

      {done ? (
        <>
          {phase.kind === "sent" ? (
            <Banner tone="success">Thanks — a reviewer will look at it.</Banner>
          ) : (
            <Banner tone="warn">{phase.message}</Banner>
          )}
          <Button variant="primary" block onClick={onClose} data-autofocus>
            Done
          </Button>
        </>
      ) : (
        <form className={styles.form} onSubmit={(e) => void submit(e)} noValidate>
          <fieldset className={styles.fieldset} aria-describedby={phase.kind === "editing" && phase.error ? errorId : undefined}>
            <legend className={styles.legend}>What&apos;s wrong?</legend>
            {REPORT_REASONS.map((r, i) => (
              <label key={r.value} className={styles.radio}>
                <input
                  id={`${id}-reason-${i}`}
                  type="radio"
                  name={`${id}-reason`}
                  value={r.value}
                  checked={reason === r.value}
                  data-autofocus={i === 0 ? true : undefined}
                  onChange={() => {
                    setReason(r.value);
                    if (phase.kind === "editing" && phase.error) setPhase({ kind: "editing", error: null });
                  }}
                />
                <span>{r.label}</span>
              </label>
            ))}
          </fieldset>
          <div className={styles.field}>
            <label htmlFor={detailsId} className={styles.legend}>
              Tell us more (optional)
            </label>
            <textarea
              id={detailsId}
              className={styles.textarea}
              placeholder="How would you say it?"
              maxLength={REPORT_DETAILS_MAX}
              value={details}
              aria-describedby={counterId}
              onChange={(e) => setDetails(e.target.value.slice(0, REPORT_DETAILS_MAX))}
            />
            <span id={counterId} className={styles.counter}>
              {details.length} of {REPORT_DETAILS_MAX} characters
            </span>
          </div>
          {phase.kind === "editing" && phase.error ? (
            <p id={errorId} className={styles.error} role="alert">
              {phase.error}
            </p>
          ) : null}
          <Button type="submit" variant="primary" block disabled={phase.kind === "sending"}>
            {phase.kind === "sending" ? "Sending…" : "Send report"}
          </Button>
          <p className={styles.note}>Goes to {language} reviewers. We&apos;ll tell you when it&apos;s fixed.</p>
        </form>
      )}
    </Sheet>
  );
}
