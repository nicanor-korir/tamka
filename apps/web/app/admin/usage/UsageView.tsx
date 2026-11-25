import { Banner } from "@tamka/ui";
import Link from "next/link";
import type { ReactNode } from "react";
import { day, moment } from "@/lib/admin/api";
import { PERIODS, barWidth, exerciseLabel, ms, percent, type Usage } from "@/lib/admin/usage";
import styles from "../admin.module.css";

/** A count cell: zeros are muted so the numbers that matter stand out. */
function N({ n }: { n: number }) {
  return <td className={`${styles.num} tk-mono ${n === 0 ? styles.zero : ""}`}>{n}</td>;
}

/** A number with a bar after it. The bar only repeats the number (aria-hidden). */
function BarCell({ text, share }: { text: string; share: number | null }) {
  return (
    <td className={styles.num}>
      <span className={styles.barCell}>
        <span className="tk-mono">{text}</span>
        <span className={`tk-bar ${styles.bar}`} aria-hidden="true">
          <span className={styles.barFill} style={{ width: barWidth(share) }} />
        </span>
      </span>
    </td>
  );
}

function Table({ id, caption, head, children }: { id: string; caption: string; head: string[]; children: ReactNode }) {
  return (
    <div className={styles.scroll} role="region" aria-labelledby={id} tabIndex={0}>
      <table className={styles.table}>
        <caption id={id}>{caption}</caption>
        <thead>
          <tr>
            {head.map((h, i) => (
              <th key={h} scope="col" className={i === 0 ? undefined : styles.num}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

/**
 * /admin/usage (M7-03): product analytics (completion, accuracy, reviews, reports) from Tamka's
 * own pseudonymous events, and the API's request numbers. Server-rendered from GET
 * /v1/admin/usage; the queries are the documented ones in apps/api/tamka/analytics/queries.sql.
 */
export function UsageView({ usage }: { usage: Usage }) {
  const t = usage.totals;
  const maxStarted = Math.max(1, ...usage.by_day.map((d) => d.started));
  const names = Object.fromEntries(usage.by_language.map((l) => [l.lang, l.name]));
  return (
    <>
      <div className={styles.head}>
        <h1 className={styles.title}>Usage</h1>
        <p className={styles.lead}>
          What learners did in the last {usage.window_days} days, from Tamka&apos;s own events. They carry no email, account id, IP address or free text; a learner is a
          key that changes every {usage.key_rotation_days || "∞"} days.
        </p>
        <nav className={styles.periods} aria-label="Period">
          {PERIODS.map((p) => (
            <Link key={p} href={p === 7 ? "/admin/usage" : `/admin/usage?days=${p}`} aria-current={p === usage.window_days ? "page" : undefined}>
              Last {p} days
            </Link>
          ))}
        </nav>
      </div>
      {usage.analytics_enabled ? null : <Banner tone="warn">Product analytics are off (ANALYTICS_ENABLED=false): nothing new is recorded.</Banner>}

      <section className={`tk-card ${styles.panel}`} aria-labelledby="totals-title">
        <div className={styles.panelHead}>
          <h2 id="totals-title" className={styles.h2}>
            In short
          </h2>
          <p className={styles.caption}>
            {day(usage.since)} to {moment(usage.until)}
          </p>
        </div>
        <dl className={styles.facts}>
          <div>
            <dt>Lessons started</dt>
            <dd className="tk-mono">{t.lessons_started}</dd>
          </div>
          <div>
            <dt>Lessons completed</dt>
            <dd>
              <span className="tk-mono">{t.lessons_completed}</span> · completion rate {percent(t.completion_rate)}
            </dd>
          </div>
          <div>
            <dt>Answers</dt>
            <dd>
              <span className="tk-mono">{t.answers}</span> · accuracy {percent(t.accuracy)}
            </dd>
          </div>
          <div>
            <dt>Review sessions</dt>
            <dd>
              <span className="tk-mono">{t.review_sessions}</span> · {t.cards_reviewed} cards reviewed
            </dd>
          </div>
          <div>
            <dt>Reports from learners</dt>
            <dd>
              <span className="tk-mono">{t.reports}</span> · {t.reports_per_100_lessons === null ? "no lessons completed" : `${t.reports_per_100_lessons} per 100 lessons`}
            </dd>
          </div>
          <div>
            <dt>Learners</dt>
            <dd>
              <span className="tk-mono">{t.learners}</span> · at most (keys rotate)
            </dd>
          </div>
        </dl>
      </section>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="days-title">
        <div className={styles.panelHead}>
          <h2 id="days-title" className={styles.h2}>
            Lessons per day
          </h2>
          <p className={styles.caption}>Started = the first answer of a run reached the server. Days are UTC; a lesson started one day and finished the next counts on both.</p>
        </div>
        <Table id="days-caption" caption="Lessons started and completed per day" head={["Day", "Started", "Completed", "Completion rate"]}>
          {usage.by_day.map((d) => (
            <tr key={d.day}>
              <th scope="row">{day(d.day)}</th>
              <BarCell text={String(d.started)} share={d.started / maxStarted} />
              <N n={d.completed} />
              <td className={`${styles.num} tk-mono`}>{percent(d.completion_rate)}</td>
            </tr>
          ))}
        </Table>
      </section>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="langs-title">
        <h2 id="langs-title" className={styles.h2}>
          By language
        </h2>
        {usage.by_language.length === 0 ? (
          <p className={styles.muted}>No events in this period.</p>
        ) : (
          <Table
            id="langs-caption"
            caption="Lessons, answers, reviews and reports per language"
            head={["Language", "Started", "Completed", "Completion rate", "Answers", "Accuracy", "Review sessions", "Reports per 100 lessons"]}
          >
            {usage.by_language.map((l) => (
              <tr key={l.lang}>
                <th scope="row">{l.name}</th>
                <N n={l.lessons_started} />
                <N n={l.lessons_completed} />
                <BarCell text={percent(l.completion_rate)} share={l.completion_rate} />
                <N n={l.answers} />
                <td className={`${styles.num} tk-mono`}>{percent(l.accuracy)}</td>
                <N n={l.review_sessions} />
                <td className={`${styles.num} tk-mono`}>
                  {l.reports_per_100_lessons ?? "—"} <span className={styles.muted}>({l.reports})</span>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </section>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="lessons-title">
        <h2 id="lessons-title" className={styles.h2}>
          Lessons
        </h2>
        {usage.by_lesson.length === 0 ? (
          <p className={styles.muted}>No lesson started in this period.</p>
        ) : (
          <Table id="lessons-caption" caption="The most started lessons and how many were completed" head={["Lesson", "Language", "Started", "Completed", "Completion rate"]}>
            {usage.by_lesson.map((l) => (
              <tr key={l.lesson_id} data-lesson={l.lesson_id}>
                <th scope="row">
                  {l.title ?? l.lesson_id} <span className={`tk-mono ${styles.muted}`}>{l.lesson_id}</span>
                </th>
                <td className={styles.num}>{l.lang ? (names[l.lang] ?? l.lang) : "—"}</td>
                <N n={l.started} />
                <N n={l.completed} />
                <BarCell text={percent(l.completion_rate)} share={l.completion_rate} />
              </tr>
            ))}
          </Table>
        )}
      </section>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="types-title">
        <div className={styles.panelHead}>
          <h2 id="types-title" className={styles.h2}>
            Answers by exercise
          </h2>
          <p className={styles.caption}>Accuracy counts answers that were right, or right but for the diacritics.</p>
        </div>
        {usage.by_item_type.length === 0 ? (
          <p className={styles.muted}>No answers in this period.</p>
        ) : (
          <Table id="types-caption" caption="Answers and accuracy per exercise type, in lessons and reviews" head={["Exercise", "In", "Answers", "Accuracy"]}>
            {usage.by_item_type.map((r) => (
              <tr key={`${r.item_type ?? ""}:${r.context ?? ""}`}>
                <th scope="row">{exerciseLabel(r.item_type)}</th>
                <td className={styles.num}>{r.context === "review" ? "Reviews" : "Lessons"}</td>
                <N n={r.answers} />
                <BarCell text={percent(r.accuracy)} share={r.accuracy} />
              </tr>
            ))}
          </Table>
        )}
      </section>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="requests-title">
        <div className={styles.panelHead}>
          <h2 id="requests-title" className={styles.h2}>
            API requests
          </h2>
          <p className={styles.caption}>
            Since this API worker started ({moment(usage.requests.since)}); the API runs more than one, each counting its own. p50 and p95 over each route&apos;s last{" "}
            {usage.requests.sample_size} requests. Prometheus format: <span className="tk-mono">/metrics</span>, inside the server only.
          </p>
        </div>
        {usage.requests.routes.length === 0 ? (
          <p className={styles.muted}>No requests yet.</p>
        ) : (
          <Table id="requests-caption" caption="Requests per route" head={["Route", "Requests", "4xx", "5xx", "p50", "p95"]}>
            {usage.requests.routes.map((r) => (
              <tr key={`${r.method} ${r.route}`}>
                <th scope="row" className={`tk-mono ${styles.wrap}`}>
                  {r.method} {r.route}
                </th>
                <N n={r.requests} />
                <N n={r.errors_4xx} />
                <N n={r.errors_5xx} />
                <td className={`${styles.num} tk-mono`}>{ms(r.p50_ms)}</td>
                <td className={`${styles.num} tk-mono`}>{ms(r.p95_ms)}</td>
              </tr>
            ))}
          </Table>
        )}
      </section>
    </>
  );
}
