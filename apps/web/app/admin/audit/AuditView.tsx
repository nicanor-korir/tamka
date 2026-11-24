import Link from "next/link";
import { EVENT_LABEL, ROLE_LABEL, moment, query, type RoleEvent, type RoleEventsPage } from "@/lib/admin/api";
import styles from "../admin.module.css";

export interface AuditFilters {
  lang: string;
  event: string;
  role: string;
}

const EVENTS: RoleEvent["event"][] = ["invited", "declined", "granted", "revoked"];

/**
 * /admin/audit (A-01): the append-only role audit log (`role_events`), newest first. Admins see
 * the person's and the actor's email (from their accounts; the log itself stores no address).
 */
export function AuditView({
  page,
  filters,
  languages,
  before,
}: {
  page: RoleEventsPage;
  filters: AuditFilters;
  languages: Array<{ code: string; name: string }>;
  /** The page's own cursor ("" = the newest events). */
  before: string;
}) {
  const names = Object.fromEntries(languages.map((l) => [l.code, l.name]));
  const filtered = Boolean(filters.lang || filters.event || filters.role);
  return (
    <>
      <div className={styles.head}>
        <h1 className={styles.title}>Audit log</h1>
        <p className={styles.lead}>
          Every invitation, decline, grant and revoke, from the app and the admin CLI. Nothing here can be edited or deleted.
        </p>
      </div>

      <form className={`tk-card ${styles.filters} ${styles.form}`} method="get" action="/admin/audit" aria-label="Filter the audit log">
        <div className={styles.field}>
          <label htmlFor="audit-lang">Language</label>
          <select id="audit-lang" name="lang" className={`tk-input ${styles.select}`} defaultValue={filters.lang}>
            <option value="">Any language</option>
            {languages.map((l) => (
              <option key={l.code} value={l.code}>
                {l.name}
              </option>
            ))}
          </select>
        </div>
        <div className={styles.field}>
          <label htmlFor="audit-event">Action</label>
          <select id="audit-event" name="event" className={`tk-input ${styles.select}`} defaultValue={filters.event}>
            <option value="">Any action</option>
            {EVENTS.map((e) => (
              <option key={e} value={e}>
                {EVENT_LABEL[e]}
              </option>
            ))}
          </select>
        </div>
        <div className={styles.field}>
          <label htmlFor="audit-role">Role</label>
          <select id="audit-role" name="role" className={`tk-input ${styles.select}`} defaultValue={filters.role}>
            <option value="">Any role</option>
            {(["reviewer", "lead", "admin"] as const).map((r) => (
              <option key={r} value={r}>
                {ROLE_LABEL[r]}
              </option>
            ))}
          </select>
        </div>
        <button type="submit" className="tk-btn">
          Filter
        </button>
        {filtered ? (
          <Link className="tk-btn tk-btn-ghost" href="/admin/audit">
            Clear
          </Link>
        ) : null}
      </form>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="events-title">
        <h2 id="events-title" className={styles.h2}>
          Role changes
        </h2>
        {page.events.length === 0 ? (
          <p className={styles.muted}>{filtered ? "No role changes match these filters." : "No role changes yet."}</p>
        ) : (
          <div className={styles.scroll} role="region" aria-labelledby="events-caption" tabIndex={0}>
            <table className={styles.table}>
              <caption id="events-caption">{before ? "Older role changes, newest first" : "Role changes, newest first"}</caption>
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">Action</th>
                  <th scope="col">Role</th>
                  <th scope="col">Language</th>
                  <th scope="col">Person</th>
                  <th scope="col">By</th>
                  <th scope="col">Email sent</th>
                </tr>
              </thead>
              <tbody>
                {page.events.map((e) => (
                  <tr key={e.id} data-event-id={e.id}>
                    <th scope="row">{moment(e.created_at)}</th>
                    <td>{EVENT_LABEL[e.event]}</td>
                    <td>{ROLE_LABEL[e.role]}</td>
                    <td>{e.lang ? (names[e.lang] ?? e.lang) : <span className={styles.muted}>All</span>}</td>
                    <td className={styles.wrap}>{e.user ? (e.user.deleted ? <span className={styles.muted}>Deleted account</span> : (e.user.email ?? "An account without an email")) : <span className={styles.muted}>Applicant (no account)</span>}</td>
                    <td className={styles.wrap}>{e.actor ? (e.actor.deleted ? <span className={styles.muted}>Deleted account</span> : (e.actor.email ?? "An account without an email")) : <span className={styles.muted}>Admin CLI</span>}</td>
                    <td>{e.event === "invited" || e.event === "declined" ? (e.emailed ? "Yes" : "No") : <span className={styles.muted}>–</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {before || page.next_before ? (
          <nav className={styles.pager} aria-label="Audit log pages">
            {before ? (
              <Link className="tk-btn" href={`/admin/audit${query({ ...filters })}`}>
                Newest
              </Link>
            ) : null}
            {page.next_before ? (
              <Link className="tk-btn" href={`/admin/audit${query({ ...filters, before: page.next_before })}`}>
                Older
              </Link>
            ) : null}
          </nav>
        ) : null}
      </section>
    </>
  );
}
