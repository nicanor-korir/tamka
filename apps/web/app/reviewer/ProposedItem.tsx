import { Icon } from "@tamka/ui";
import type { ReactNode } from "react";
import { langTag, languageName } from "@/lib/lesson/language";
import type { ReviewItem } from "@/lib/trust/types";
import styles from "./reviewer.module.css";

/** Exercise types in plain words (queue subtitles and the task card). */
const TYPE_LABEL: Record<string, string> = {
  choose_meaning: "Choose the meaning",
  choose_target: "Choose the phrase",
  listen_type: "Type what you hear",
  match_pairs: "Match pairs",
  speak_compare: "Say it",
};
export const typeLabel = (type: string | null): string => (type ? (TYPE_LABEL[type] ?? type) : "Item");

/**
 * The item under review, rendered for its type (M5-03): what the learner is shown and the answer
 * key, with the correct option marked by an icon and a word (never colour alone). `audio` (the
 * speaker with its source label) sits in the target-language pane, next to the target text.
 */
export function ProposedItem({ item, lang, audio }: { item: ReviewItem; lang: string; audio: ReactNode }) {
  const tag = langTag(lang);
  const name = languageName(lang);
  const { prompt, answer } = item;

  const optionList = (options: string[], targetLang: boolean) => (
    <ol className={styles.options} aria-label="Options">
      {options.map((o, i) => {
        const correct = i === answer.correct;
        return (
          <li key={`${i}-${o}`} className={correct ? styles.correctOption : undefined} data-correct={correct || undefined}>
            <span lang={targetLang ? tag : undefined}>{o}</span>
            {correct ? (
              <span className={styles.correctTag}>
                <Icon name="check" />
                Correct
              </span>
            ) : null}
          </li>
        );
      })}
    </ol>
  );

  if (item.type === "choose_meaning") {
    return (
      <div className={styles.proposed}>
        <div className={`${styles.pane} ${styles.targetPane}`}>
          <p className={styles.paneLabel}>Proposed {name}</p>
          <div className={styles.targetRow}>
            <p className={styles.target} lang={tag}>
              {prompt.text}
            </p>
            {audio}
          </div>
        </div>
        <div className={styles.pane}>
          <p className={styles.paneLabel}>English options</p>
          {optionList(answer.options ?? [], false)}
        </div>
      </div>
    );
  }
  if (item.type === "choose_target") {
    return (
      <div className={styles.proposed}>
        <div className={styles.pane}>
          <p className={styles.paneLabel}>English source</p>
          <p className={styles.source}>{prompt.text_en}</p>
        </div>
        <div className={`${styles.pane} ${styles.targetPane}`}>
          <p className={styles.paneLabel}>Proposed {name} options</p>
          <div className={styles.targetRow}>
            {optionList(answer.options ?? [], true)}
            {audio}
          </div>
        </div>
      </div>
    );
  }
  if (item.type === "listen_type") {
    return (
      <div className={styles.proposed}>
        <div className={styles.pane}>
          <p className={styles.paneLabel}>English hint</p>
          <p className={styles.source}>{prompt.hint_en ?? "No hint"}</p>
        </div>
        <div className={`${styles.pane} ${styles.targetPane}`}>
          <p className={styles.paneLabel}>Accepted {name} answers</p>
          <div className={styles.targetRow}>
            <ul className={styles.options} aria-label="Accepted answers">
              {(answer.accepted ?? []).map((a) => (
                <li key={a}>
                  <span lang={tag}>{a}</span>
                </li>
              ))}
            </ul>
            {audio}
          </div>
        </div>
      </div>
    );
  }
  if (item.type === "match_pairs") {
    return (
      <div className={`${styles.pane} ${styles.targetPane}`}>
        <div className={styles.targetRow}>
          <p className={styles.paneLabel}>{prompt.instruction ?? "Match the pairs"}</p>
          {audio}
        </div>
        <table className={styles.pairs}>
          <thead>
            <tr>
              <th scope="col">{name}</th>
              <th scope="col">English</th>
            </tr>
          </thead>
          <tbody>
            {(answer.pairs ?? []).map(([t, en]) => (
              <tr key={`${t}-${en}`}>
                <td lang={tag}>{t}</td>
                <td>{en}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  return (
    <div className={styles.pane}>
      <div className={styles.targetRow}>
        <p className={styles.paneLabel}>{typeLabel(item.type)}</p>
        {audio}
      </div>
      <pre className={styles.raw}>{JSON.stringify({ prompt, answer }, null, 2)}</pre>
    </div>
  );
}
