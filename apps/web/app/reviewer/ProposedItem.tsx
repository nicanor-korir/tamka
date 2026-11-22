import { Icon } from "@tamka/ui";
import { langTag, languageName } from "@/lib/lesson/language";
import type { ReviewItem } from "@/lib/trust/types";
import styles from "./reviewer.module.css";

const TYPE_LABEL: Record<string, string> = {
  choose_meaning: "Choose the meaning",
  choose_target: "Translate (choose the words)",
  listen_type: "Type what you hear",
  match_pairs: "Match pairs",
  speak_compare: "Say it",
};
export const typeLabel = (type: string | null): string => (type ? (TYPE_LABEL[type] ?? type) : "Item");

/**
 * The item under review, rendered for its type (M5-03): what the learner is shown and the answer
 * key, with the correct option marked by an icon and a word (never colour alone).
 */
export function ProposedItem({ item, lang }: { item: ReviewItem; lang: string }) {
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
        <div className={styles.pane}>
          <p className={styles.paneLabel}>Proposed {name}</p>
          <p className={styles.target} lang={tag}>
            {prompt.text}
          </p>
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
        <div className={styles.pane}>
          <p className={styles.paneLabel}>Proposed {name} options</p>
          {optionList(answer.options ?? [], true)}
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
        <div className={styles.pane}>
          <p className={styles.paneLabel}>Accepted {name} answers</p>
          <ul className={styles.options} aria-label="Accepted answers">
            {(answer.accepted ?? []).map((a) => (
              <li key={a}>
                <span lang={tag}>{a}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    );
  }
  if (item.type === "match_pairs") {
    return (
      <div className={styles.pane}>
        <p className={styles.paneLabel}>{prompt.instruction ?? "Match the pairs"}</p>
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
      <p className={styles.paneLabel}>{typeLabel(item.type)}</p>
      <pre className={styles.raw}>{JSON.stringify({ prompt, answer }, null, 2)}</pre>
    </div>
  );
}
