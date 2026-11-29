import Link from "next/link";
import { day } from "@/lib/admin/api";
import type { ListeningTestsPage } from "@/lib/listening/api";
import styles from "../admin.module.css";
import { UploadPanel } from "./UploadPanel";

/** The list of listening tests and the upload panel (R-13). Server component. */
export function ListeningView({ page }: { page: ListeningTestsPage }) {
  return (
    <>
      <div className={styles.head}>
        <h1 className={styles.title}>Listening tests</h1>
        <p className={styles.lead}>
          Blind A/B pairs, one real recording and one synthetic voice each, for invited native listeners. Only the rendered clips are uploaded, never a
          model. Listeners need no account: each gets their own link.
        </p>
      </div>

      <UploadPanel maxMb={page.max_mb} maxPairs={page.max_pairs} />

      <section className={`tk-card ${styles.panel}`} aria-labelledby="tests-title">
        <div className={styles.panelHead}>
          <h2 id="tests-title" className={styles.h2}>
            Tests
          </h2>
        </div>
        {page.tests.length === 0 ? (
          <p className={styles.muted}>No listening tests yet.</p>
        ) : (
          <div className={styles.scroll} role="region" aria-labelledby="tests-caption" tabIndex={0}>
            <table className={styles.table}>
              <caption id="tests-caption">Listening tests, newest first</caption>
              <thead>
                <tr>
                  <th scope="col">Test</th>
                  <th scope="col">Language</th>
                  <th scope="col">Status</th>
                  <th scope="col" className={styles.num}>
                    Pairs
                  </th>
                  <th scope="col" className={styles.num}>
                    Listeners
                  </th>
                  <th scope="col" className={styles.num}>
                    Active links
                  </th>
                  <th scope="col">Uploaded</th>
                </tr>
              </thead>
              <tbody>
                {page.tests.map((t) => (
                  <tr key={t.id}>
                    <th scope="row">
                      <Link className="tk-link" href={`/admin/listening/${t.id}`}>
                        {t.title}
                      </Link>
                    </th>
                    <td className="tk-mono">{t.lang}</td>
                    <td>{t.status === "open" ? "Open" : "Closed"}</td>
                    <td className={`${styles.num} tk-mono`}>{t.pairs}</td>
                    <td className={`${styles.num} tk-mono`}>{t.listeners}</td>
                    <td className={`${styles.num} tk-mono`}>{t.active_invites}</td>
                    <td>{day(t.created_at)}</td>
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
