import { Banner } from "@tamka/ui";
import Link from "next/link";
import { moment, query } from "@/lib/admin/api";
import { PERIODS, SOURCE_LABEL, type ErrorsPage } from "@/lib/admin/usage";
import styles from "../admin.module.css";

const SOURCES: Array<{ value: ErrorsPage["source"]; label: string }> = [
  { value: "", label: "All" },
  { value: "api", label: "API" },
  { value: "web", label: "Browser" },
];

const href = (source: string, days: number) => `/admin/errors${query({ source, days: days === 7 ? "" : days })}`;

/**
 * /admin/errors (M7-03): unhandled API errors and browser error reports, grouped by fingerprint,
 * newest first. Messages are scrubbed on the server (no email, token, IP address, id or query
 * string); nothing here identifies a learner. Server-rendered from GET /v1/admin/errors.
 */
export function ErrorsView({ page }: { page: ErrorsPage }) {
  return (
    <>
      <div className={styles.head}>
        <h1 className={styles.title}>Errors</h1>
        <p className={styles.lead}>
          Unhandled API errors and the errors browsers report, grouped. Messages are scrubbed before they&apos;re kept: no email, token, IP address, id or query string.
          Kept {page.retention_days} days.
        </p>
        <nav className={styles.periods} aria-label="Where">
          {SOURCES.map((s) => (
            <Link key={s.value || "all"} href={href(s.value, page.window_days)} aria-current={s.value === page.source ? "page" : undefined}>
              {s.label}
            </Link>
          ))}
        </nav>
        <nav className={styles.periods} aria-label="Period">
          {PERIODS.map((p) => (
            <Link key={p} href={href(page.source, p)} aria-current={p === page.window_days ? "page" : undefined}>
              Last {p} days
            </Link>
          ))}
        </nav>
      </div>
      {page.reporter === "none" ? (
        <Banner tone="info">
          No error-tracking service is connected (ERROR_TRACKING_DSN is empty), so errors stay here and in the API&apos;s log. Connecting Sentry or GlitchTip is the
          owner&apos;s call: docs/11 → Observability.
        </Banner>
      ) : null}

      <section className={`tk-card ${styles.panel}`} aria-labelledby="errors-title">
        <div className={styles.panelHead}>
          <h2 id="errors-title" className={styles.h2}>
            {page.events} {page.events === 1 ? "error" : "errors"} in {page.groups.length} {page.groups.length === 1 ? "group" : "groups"}
          </h2>
          <p className={styles.caption}>The last {page.window_days} days. The request id finds the full, scrubbed log line on the server.</p>
        </div>
        {page.groups.length === 0 ? (
          <p className={styles.muted}>No errors in this period.</p>
        ) : (
          <div className={styles.scroll} role="region" aria-labelledby="errors-caption" tabIndex={0}>
            <table className={styles.table}>
              <caption id="errors-caption">Errors grouped by fingerprint, newest first</caption>
              <thead>
                <tr>
                  <th scope="col">Last seen</th>
                  <th scope="col">Where</th>
                  <th scope="col">Error</th>
                  <th scope="col">Route</th>
                  <th scope="col" className={styles.num}>
                    Count
                  </th>
                  <th scope="col">First seen</th>
                  <th scope="col">Release</th>
                  <th scope="col">Last request id</th>
                </tr>
              </thead>
              <tbody>
                {page.groups.map((g) => (
                  <tr key={g.fingerprint} data-fingerprint={g.fingerprint}>
                    <th scope="row">{moment(g.last_seen)}</th>
                    <td>{SOURCE_LABEL[g.source]}</td>
                    <td className={styles.message}>
                      <span className="tk-mono">{g.kind}</span>: {g.message}
                    </td>
                    <td className={`tk-mono ${styles.wrap}`}>{g.route ?? "—"}</td>
                    <td className={`${styles.num} tk-mono`}>{g.count}</td>
                    <td>{moment(g.first_seen)}</td>
                    <td className="tk-mono">{g.releases.length > 0 ? g.releases.map((r) => r.slice(0, 7)).join(", ") : "—"}</td>
                    <td className={`tk-mono ${styles.wrap}`}>{g.last_request_id ?? "—"}</td>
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
