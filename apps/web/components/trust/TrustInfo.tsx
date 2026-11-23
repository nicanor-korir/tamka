"use client";

import { Button, TRUST_EXPLAINER, TrustBadge, type BadgeTrustStatus } from "@tamka/ui";
import { useId, useRef, useState } from "react";
import { checkedByText, provenanceText, type CheckedBy, type Origin } from "@/lib/trust/provenance";
import type { ReportTarget } from "@/lib/trust/types";
import dynamic from "next/dynamic";

// Opened only on a tap, so they load then (M7-02 JS budget: not in a lesson's first load).
const Sheet = dynamic(() => import("./Sheet").then((m) => m.Sheet), { ssr: false });
const ReportSheet = dynamic(() => import("./ReportSheet").then((m) => m.ReportSheet), { ssr: false });
import styles from "./trust.module.css";

export interface TrustInfoProps {
  status: BadgeTrustStatus;
  /** Shorter badge text (e.g. "Verified" on word cards). */
  label?: string;
  /** The item to report. Without one (lexicon words), the explainer says where reports go instead. */
  report?: ReportTarget;
  /** Shown instead of "Report a problem" when there's nothing to report from here. */
  noReportNote?: string;
  /** Where the content came from; missing reads "Source not recorded." (lib/trust/provenance.ts). */
  origin?: Origin | null;
  /** Verified content: how many reviewers signed it, and the language they speak. Counts only. */
  checkedBy?: CheckedBy | null;
}

/**
 * A trust badge that explains itself (M5-01): tapping it opens a sheet saying what Native-verified,
 * Pending review or AI-generated means, with "Report a problem" for the item (M5-04).
 */
export function TrustInfo({ status, label, report, noReportNote, origin, checkedBy }: TrustInfoProps) {
  const id = useId();
  const [open, setOpen] = useState<"explainer" | "report" | null>(null);
  const explainer = TRUST_EXPLAINER[status];
  // Only verified content says who checked it; pending items keep their explainer as it is.
  const checked = status === "verified" ? checkedByText(checkedBy) : null;
  const titleId = `${id}-title`;
  const badgeRef = useRef<HTMLButtonElement>(null);

  return (
    <>
      <TrustBadge ref={badgeRef} status={status} label={label} expanded={open !== null} onOpen={() => setOpen("explainer")} />
      {open === "explainer" ? (
        <Sheet labelledBy={titleId} onClose={() => setOpen(null)} returnFocus={badgeRef}>
          <h2 id={titleId} className={styles.title}>
            {explainer.title}
          </h2>
          <p className={styles.explainText}>{explainer.text}</p>
          {checked ? (
            <p className={styles.explainText} data-checked-by>
              <b>{checked}</b>
            </p>
          ) : null}
          <p className={styles.explainText} data-provenance>
            <b>Where it came from:</b> {provenanceText(origin, status)}
          </p>
          <ul className={styles.legendList} aria-label="What the badges mean">
            {(Object.keys(TRUST_EXPLAINER) as BadgeTrustStatus[])
              .filter((s) => s !== status)
              .map((s) => (
                <li key={s}>
                  <TrustBadge status={s} />
                  <span>{TRUST_EXPLAINER[s].text}</span>
                </li>
              ))}
          </ul>
          {report ? (
            <>
              <p className={styles.explainText}>Something wrong with it? Tell us and a native reviewer will check.</p>
              <Button variant="primary" block onClick={() => setOpen("report")} data-autofocus>
                Report a problem
              </Button>
            </>
          ) : (
            <p className={styles.explainText}>{noReportNote ?? "Something wrong? Use “Report a problem” on a lesson that uses it."}</p>
          )}
        </Sheet>
      ) : null}
      {open === "report" && report ? <ReportSheet target={report} onClose={() => setOpen(null)} returnFocus={badgeRef} /> : null}
    </>
  );
}

/** "Report a problem" as a link-styled button that opens the report sheet (feedback sheet entry point). */
export function ReportButton({ target, className }: { target: ReportTarget; className?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className={`${styles.reportLink} ${className ?? ""}`} aria-haspopup="dialog" onClick={() => setOpen(true)}>
        Report a problem
      </button>
      {open ? <ReportSheet target={target} onClose={() => setOpen(false)} /> : null}
    </>
  );
}
