import { Tag } from "@tamka/ui";
import Link from "next/link";
import { day, overturnedLine, type ReviewerQuality } from "@/lib/admin/api";
import styles from "../admin.module.css";

/**
 * /admin/reviewers (A-01): per reviewer and language, their decisions, and how many of their
 * approvals someone else later rejected or corrected (P7's agreement figure; a percentage from 10
 * approvals). A light signal for the owner, not a rule.
 */
export function ReviewersView({
  reviewers,
  lang,
  languages,
}: {
  reviewers: ReviewerQuality[];
  lang: string;
  languages: Array<{ code: string; name: string }>;
}) {
  const names = Object.fromEntries(languages.map((l) => [l.code, l.name]));
  const nameOf = (code: string) => names[code] ?? code;
  return (
    <>
      <div className={styles.head}>
        <h1 className={styles.title}>Reviewer quality</h1>
        <p className={styles.lead}>
          Decisions per reviewer and language, and how many approvals someone else later rejected or corrected at the same revision. It&apos;s a hint, not a
          rule: two approvals still verify, and a lead&apos;s counts as two.
        </p>
      </div>

      <form className={`tk-card ${styles.filters} ${styles.form}`} method="get" action="/admin/reviewers" aria-label="Pick a language">
        <div className={styles.field}>
          <label htmlFor="reviewers-lang">Language</label>
          <select id="reviewers-lang" name="lang" className={`tk-input ${styles.select}`} defaultValue={lang}>
            <option value="">Every language</option>
            {languages.map((l) => (
              <option key={l.code} value={l.code}>
                {l.name}
              </option>
            ))}
          </select>
        </div>
        <button type="submit" className="tk-btn">
          Show
        </button>
      </form>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="quality-title">
        <h2 id="quality-title" className={styles.h2}>
          Reviewers
        </h2>
        {reviewers.length === 0 ? (
          <p className={styles.muted}>
            {lang ? `No reviewers for ${nameOf(lang)} yet.` : "No reviewers yet."}{" "}
            <Link className="tk-link" href="/admin/people">
              Grant a role
            </Link>
          </p>
        ) : (
          <div className={styles.scroll} role="region" aria-labelledby="quality-caption" tabIndex={0}>
            <table className={styles.table}>
              <caption id="quality-caption">{lang ? `${nameOf(lang)} reviewers` : "Reviewers by language"}, leads first</caption>
              <thead>
                <tr>
                  <th scope="col">Reviewer</th>
                  <th scope="col">Language</th>
                  <th scope="col" className={styles.num}>
                    Decisions
                  </th>
                  <th scope="col" className={styles.num}>
                    Approvals
                  </th>
                  <th scope="col" className={styles.num}>
                    Later rejected or corrected
                  </th>
                  <th scope="col">Last active</th>
                </tr>
              </thead>
              <tbody>
                {reviewers.map((r) => (
                  <tr key={`${r.lang}:${r.user_id}`}>
                    <th scope="row" className={styles.wrap}>
                      {r.deleted ? <span className={styles.muted}>Deleted account</span> : (r.email ?? <span className={styles.muted}>No email</span>)}
                      {r.is_lead ? (
                        <span className={styles.tags}>
                          <Tag>Lead</Tag>
                        </span>
                      ) : null}
                    </th>
                    <td>{nameOf(r.lang)}</td>
                    <td className={`${styles.num} tk-mono ${r.decisions === 0 ? styles.zero : ""}`}>{r.decisions}</td>
                    <td className={`${styles.num} tk-mono ${r.approvals === 0 ? styles.zero : ""}`}>{r.approvals}</td>
                    <td className={`${styles.num} tk-mono ${r.approvals === 0 ? styles.zero : ""}`}>{overturnedLine(r)}</td>
                    <td>{day(r.last_active)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
