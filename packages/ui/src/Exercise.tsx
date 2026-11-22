import type { ButtonHTMLAttributes, ReactElement, ReactNode } from "react";
import { Button } from "./Button";
import { cx } from "./cx";
import { Icon } from "./Icon";

export type OptionStatus = "idle" | "selected" | "correct" | "incorrect";

export interface ExerciseOptionProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** Keyboard hint, 1–4. */
  keyHint: number;
  status?: OptionStatus;
  /** BCP 47 tag when the option is target-language text. */
  lang?: string;
}

const STATE_WORD: Partial<Record<OptionStatus, string>> = { correct: "Correct", incorrect: "Not this one" };

/** One answer choice. Judged states carry an icon and a word, never colour alone. */
export function ExerciseOption({ keyHint, status = "idle", lang, className, children, type = "button", ...rest }: ExerciseOptionProps): ReactElement {
  const judged = status === "correct" || status === "incorrect";
  return (
    <button
      type={type}
      className={cx("tk-option", status !== "idle" && `is-${status}`, className)}
      aria-pressed={judged ? undefined : status === "selected"}
      {...rest}
    >
      <kbd aria-hidden="true">{keyHint}</kbd>
      <span lang={lang}>{children}</span>
      {judged ? (
        <span className="tk-state">
          <Icon name={status === "correct" ? "check" : "x"} />
          {STATE_WORD[status]}
        </span>
      ) : null}
    </button>
  );
}

export type FeedbackResult = "correct" | "incorrect" | "almost";

export interface FeedbackSheetProps {
  result: FeedbackResult;
  /** Headline, e.g. "Close: check the tilde". */
  title: ReactNode;
  /** Explanation; put the correct form in <b>. */
  children?: ReactNode;
  actionLabel: string;
  onAction?: () => void;
  className?: string;
  /** Heading level of the title. Default h4; use the level that fits the page outline. */
  headingLevel?: 2 | 3 | 4;
  /** Below the action: the item's trust badge and "Report a problem" (M5-01/04). */
  extra?: ReactNode;
}

const ACTION_VARIANT = { correct: "correct", incorrect: "incorrect", almost: "almost" } as const;

/** Bottom sheet after Check. `almost` = accepted with a tip (e.g. diacritics differ). */
export function FeedbackSheet({ result, title, children, actionLabel, onAction, className, headingLevel = 4, extra }: FeedbackSheetProps): ReactElement {
  const Heading = `h${headingLevel}` as const;
  return (
    <div className={cx("tk-feedback", `is-${result}`, className)} role="status">
      <span className="tk-badge-ico">
        <Icon name={result === "incorrect" ? "x" : "check"} />
      </span>
      <div>
        <Heading className="tk-feedback-title">{title}</Heading>
        {children ? <p>{children}</p> : null}
      </div>
      <Button variant={ACTION_VARIANT[result]} onClick={onAction}>
        {actionLabel}
      </Button>
      {extra ? <div className="tk-feedback-extra">{extra}</div> : null}
    </div>
  );
}
