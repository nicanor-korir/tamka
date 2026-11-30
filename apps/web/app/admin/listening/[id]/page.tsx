import type { Metadata } from "next";
import { privateMetadata } from "@/lib/seo";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { day } from "@/lib/admin/api";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { interval, percent, verdict, type ListeningTestDetail, type Rate } from "@/lib/listening/api";
import { AdminProblem, AdminShell, LOGIN } from "../../AdminShell";
import styles from "../../admin.module.css";
import { InvitesPanel } from "./InvitesPanel";

export const metadata: Metadata = privateMetadata("Listening test · Admin");

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function RateCells({ r }: { r: Rate }) {
  return (
    <>
      <td className={`${styles.num} tk-mono`}>{r.n}</td>
      <td className={`${styles.num} tk-mono`}>{r.spotted}</td>
      <td className={`${styles.num} tk-mono`}>{r.fooled}</td>
      <td className={`${styles.num} tk-mono`}>{r.unsure}</td>
      <td className={`${styles.num} tk-mono`}>{percent(r.spotted_rate)}</td>
      <td className={`${styles.num} tk-mono`}>{interval(r)}</td>
    </>
  );
}

function RateHead() {
  return (
    <>
      <th scope="col" className={styles.num}>
        Listeners (n)
      </th>
      <th scope="col" className={styles.num}>
        Spotted the real one
      </th>
      <th scope="col" className={styles.num}>
        Picked the synthetic
      </th>
      <th scope="col" className={styles.num}>
        Not sure
      </th>
      <th scope="col" className={styles.num}>
        Spotted rate
      </th>
      <th scope="col" className={styles.num}>
        95% interval
      </th>
    </>
  );
}

/** /admin/listening/[id] (R-13): results with n and a Wilson 95% interval, and the invite links. */
export default async function ListeningTestRoute({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!UUID.test(id)) notFound();
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const res = await apiGet<ListeningTestDetail>(`/v1/admin/listening/${id}`, { session: true });
  if (!res.ok) {
    if (res.status === 401) redirect(LOGIN);
    if (res.status === 404) notFound();
    return <AdminProblem status={res.status} code={res.code} />;
  }
  const { test, invites, results } = res.data;
  return (
    <AdminShell current="listening">
      <div className={styles.head}>
        <p>
          <Link className="tk-link" href="/admin/listening">
            All listening tests
          </Link>
        </p>
        <h1 className={styles.title}>{test.title}</h1>
        <p className={styles.lead}>
          <span className="tk-mono">{test.lang}</span> · {test.pairs} pairs · uploaded {day(test.created_at)} ·{" "}
          {test.status === "open" ? "open" : `closed ${day(test.closed_at)}`}. {results.listeners}{" "}
          {results.listeners === 1 ? "listener has" : "listeners have"} answered.
        </p>
      </div>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="systems-title">
        <div className={styles.panelHead}>
          <h2 id="systems-title" className={styles.h2}>
            Results by voice
          </h2>
          <p className={styles.caption}>
            Each pair is one real recording and one synthetic clip; listeners pick the one they think is a real person. A spotted rate near 50% means they
            can&apos;t tell the voice from the real one. Not sure answers are left out of the rate. The interval treats every answer as independent, so
            with few listeners read it as a guide, together with n.
          </p>
        </div>
        <div className={styles.scroll} role="region" aria-labelledby="systems-caption" tabIndex={0}>
          <table className={styles.table}>
            <caption id="systems-caption">Results by voice (system)</caption>
            <thead>
              <tr>
                <th scope="col">Voice</th>
                <th scope="col" className={styles.num}>
                  Pairs
                </th>
                <RateHead />
                <th scope="col">Reading</th>
              </tr>
            </thead>
            <tbody>
              {results.systems.map((s) => (
                <tr key={s.system}>
                  <th scope="row" className="tk-mono">
                    {s.system}
                  </th>
                  <td className={`${styles.num} tk-mono`}>{s.pairs}</td>
                  <RateCells r={s} />
                  <td>{verdict(s)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="pairs-title">
        <div className={styles.panelHead}>
          <h2 id="pairs-title" className={styles.h2}>
            Results by pair
          </h2>
        </div>
        <div className={styles.scroll} role="region" aria-labelledby="pairs-caption" tabIndex={0}>
          <table className={styles.table}>
            <caption id="pairs-caption">Results by pair (text and voice)</caption>
            <thead>
              <tr>
                <th scope="col">Text</th>
                <th scope="col">Voice</th>
                <RateHead />
              </tr>
            </thead>
            <tbody>
              {results.pairs.map((p) => (
                <tr key={p.id}>
                  <th scope="row" lang={test.lang === "kln-nandi" ? "niq" : test.lang}>
                    {p.text}
                  </th>
                  <td className="tk-mono">{p.system}</td>
                  <RateCells r={p} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <InvitesPanel test={test} invites={invites} />
    </AdminShell>
  );
}
