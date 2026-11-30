import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { param, query, type DeletionsPage, type PeoplePage } from "@/lib/admin/api";
import { adminLanguages } from "@/lib/admin/server";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { AdminProblem, AdminShell, LOGIN } from "../AdminShell";
import styles from "../admin.module.css";
import { PeopleDesk } from "./PeopleDesk";
import { ScheduledDeletions } from "./ScheduledDeletions";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("People and roles · Admin");

type Params = Record<"q" | "role" | "lang" | "offset", string | string[] | undefined>;

/**
 * /admin/people (A-01): everyone with a role (admins first), or, with `?q=`, any account whose
 * email contains it. `?role=` and `?lang=` narrow the list; `?offset=` pages it (50 a page).
 */
export default async function PeopleRoute({ searchParams }: { searchParams: Promise<Params> }) {
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const p = await searchParams;
  const q = param(p.q);
  const role = ["reviewer", "lead", "admin"].includes(param(p.role)) ? param(p.role) : "";
  const lang = param(p.lang);
  const offset = Math.max(0, Number.parseInt(param(p.offset), 10) || 0);
  const [res, languages, deletions] = await Promise.all([
    apiGet<PeoplePage>(`/v1/admin/people${query({ q, role, lang, offset: offset || null })}`, { session: true }),
    adminLanguages(),
    apiGet<DeletionsPage>("/v1/admin/deletions", { session: true }),
  ]);
  if (!res.ok) {
    if (res.status === 401) redirect(LOGIN);
    return <AdminProblem status={res.status} code={res.code} />;
  }
  return (
    <AdminShell current="people">
      <div className={styles.head}>
        <h1 className={styles.title}>People and roles</h1>
        <p className={styles.lead}>
          Reviewers check one or more languages; a lead&apos;s approval counts as two. Admins run this console. Every change is in the{" "}
          <Link className="tk-link" href="/admin/audit">
            audit log
          </Link>
          .
        </p>
      </div>

      <form className={`tk-card ${styles.filters} ${styles.form}`} method="get" action="/admin/people" role="search" aria-label="Find people">
        <div className={`${styles.field} ${styles.fieldWide}`}>
          <label htmlFor="people-q">Email contains</label>
          <input id="people-q" name="q" className="tk-input" type="search" maxLength={254} defaultValue={q} autoComplete="off" />
        </div>
        <div className={styles.field}>
          <label htmlFor="people-role">Holds role</label>
          <select id="people-role" name="role" className={`tk-input ${styles.select}`} defaultValue={role}>
            <option value="">Any role</option>
            <option value="admin">Admins</option>
            <option value="lead">Lead reviewers</option>
            <option value="reviewer">Reviewers</option>
          </select>
        </div>
        <div className={styles.field}>
          <label htmlFor="people-lang">Reviews language</label>
          <select id="people-lang" name="lang" className={`tk-input ${styles.select}`} defaultValue={lang}>
            <option value="">Any language</option>
            {languages.map((l) => (
              <option key={l.code} value={l.code}>
                {l.name}
              </option>
            ))}
          </select>
        </div>
        <button type="submit" className="tk-btn">
          Search
        </button>
        {q || role || lang ? (
          <Link className="tk-btn tk-btn-ghost" href="/admin/people">
            Clear
          </Link>
        ) : null}
      </form>

      <PeopleDesk page={res.data} languages={languages} role={role} lang={lang} />
      {deletions.ok ? <ScheduledDeletions page={deletions.data} /> : null}
    </AdminShell>
  );
}
