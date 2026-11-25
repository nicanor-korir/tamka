import Link from "next/link";
import {
  BACKUPS_DOC_URL,
  DEPLOY_WORKFLOW_URL,
  EXPORT_WORKFLOW_URL,
  JOB_LABEL,
  REPO_URL,
  TRUST_LABEL,
  day,
  jobSummary,
  moment,
  shortSha,
  type JobHeartbeat,
  type LanguageHealth,
  type Overview,
  type Status,
  type TrustKey,
} from "@/lib/admin/api";
import styles from "./admin.module.css";

const TRUST_KEYS: TrustKey[] = ["verified", "pending_review", "rejected", "ai_generated"];

/** A count cell: zeros are muted so the numbers that matter stand out. */
function N({ n }: { n: number }) {
  return <td className={`${styles.num} tk-mono ${n === 0 ? styles.zero : ""}`}>{n}</td>;
}

function TrustTable({ id, caption, rows, pick }: { id: string; caption: string; rows: LanguageHealth[]; pick: (l: LanguageHealth) => Record<TrustKey, number> }) {
  return (
    <div className={styles.scroll} role="region" aria-labelledby={id} tabIndex={0}>
      <table className={styles.table}>
        <caption id={id}>{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Language</th>
            {TRUST_KEYS.map((k) => (
              <th key={k} scope="col" className={styles.num}>
                {TRUST_LABEL[k]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((l) => (
            <tr key={l.code}>
              <th scope="row">{l.name}</th>
              {TRUST_KEYS.map((k) => (
                <N key={k} n={pick(l)[k]} />
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const JOB_STATE_LABEL = { ok: "OK", failed: "Failed", overdue: "Overdue" } as const;

/**
 * A8 (C-01): a nightly job as it last reported (`ops_heartbeats`): a state word ("OK", "Failed",
 * "Overdue": red after 36 hours without a good run), the time and the job's own summary, then a
 * link to where it lives (GitHub runs, docs/11).
 */
function JobFact({ job, staleAfter, href, linkText }: { job: JobHeartbeat | undefined; staleAfter: number; href: string; linkText: string }) {
  if (!job) {
    return (
      <dd>
        The API doesn&apos;t report it yet.{" "}
        <a className="tk-link" href={href}>
          {linkText}
        </a>
      </dd>
    );
  }
  const summary = jobSummary(job, staleAfter);
  const tone = summary.state === "overdue" ? styles.jobOverdue : summary.state === "failed" ? styles.jobFailed : "";
  return (
    <dd data-job={job.job} data-job-state={summary.state}>
      <span className={`${styles.job} ${tone}`}>{JOB_STATE_LABEL[summary.state]}</span>
      {summary.text}
      {job.last_run_at ? ` Last report ${moment(job.last_run_at)}` : ""}
      {job.detail ? `: ${job.detail}.` : job.last_run_at ? "." : ""}{" "}
      <a className="tk-link" href={href}>
        {linkText}
      </a>
    </dd>
  );
}

/**
 * /admin overview (A-01): content health per language and what's deployed. Server-rendered from
 * GET /v1/admin/overview and /v1/admin/status; nothing here is guessed. The nightly backup and the
 * review export report each run to the API (A8, C-01) and show here, with links to where they live.
 */
export function OverviewView({ overview, status }: { overview: Overview; status: Status | null }) {
  const rows = overview.languages;
  const job = (name: JobHeartbeat["job"]) => status?.jobs?.find((j) => j.job === name);
  const staleAfter = status?.stale_after_hours ?? 36;
  const waiting = rows.reduce((n, l) => n + l.applications, 0);
  return (
    <>
      <div className={styles.head}>
        <h1 className={styles.title}>Admin console</h1>
        <p className={styles.lead}>
          How each language is doing, who can review it, and what&apos;s deployed. Counts are live from the database ({moment(overview.generated_at)}).
        </p>
      </div>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="health-title">
        <div className={styles.panelHead}>
          <h2 id="health-title" className={styles.h2}>
            Content health
          </h2>
          <p className={styles.caption}>Learners only ever see verified words and items.</p>
        </div>
        <TrustTable id="words-caption" caption="Words in the lexicon, by trust status" rows={rows} pick={(l) => l.lexemes} />
        <TrustTable id="items-caption" caption="Lesson items, by trust status" rows={rows} pick={(l) => l.items} />
      </section>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="work-title">
        <div className={styles.panelHead}>
          <h2 id="work-title" className={styles.h2}>
            Review work
          </h2>
          <p className={styles.caption}>Decisions: approve, correct, reject and revoke in the last {overview.window_days} days (skips aren&apos;t counted).</p>
        </div>
        <div className={styles.scroll} role="region" aria-labelledby="work-caption" tabIndex={0}>
          <table className={styles.table}>
            <caption id="work-caption">Open tasks, reviewers and sign-ups per language</caption>
            <thead>
              <tr>
                <th scope="col">Language</th>
                <th scope="col" className={styles.num}>
                  Open item tasks
                </th>
                <th scope="col" className={styles.num}>
                  Open word tasks
                </th>
                <th scope="col" className={styles.num}>
                  AI-proposed words waiting
                </th>
                <th scope="col" className={styles.num}>
                  Lead reviewers
                </th>
                <th scope="col" className={styles.num}>
                  Reviewers
                </th>
                <th scope="col" className={styles.num}>
                  Decisions ({overview.window_days} days)
                </th>
                <th scope="col" className={styles.num}>
                  Sign-ups waiting
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((l) => (
                <tr key={l.code}>
                  <th scope="row">{l.name}</th>
                  <N n={l.open_tasks.items} />
                  <N n={l.open_tasks.words} />
                  <N n={l.pending_candidates} />
                  <N n={l.reviewers.leads} />
                  <N n={l.reviewers.regular} />
                  <N n={l.decisions_7d} />
                  <td className={`${styles.num} tk-mono`}>
                    {l.applications > 0 ? (
                      <Link className="tk-link" href={`/reviewer/applications?lang=${encodeURIComponent(l.code)}`} aria-label={`${l.applications} ${l.name} sign-ups waiting`}>
                        {l.applications}
                      </Link>
                    ) : (
                      <span className={styles.zero}>0</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className={styles.caption}>
          {waiting > 0 ? `${waiting} reviewer ${waiting === 1 ? "sign-up is" : "sign-ups are"} waiting. ` : "No reviewer sign-ups are waiting. "}
          <Link className="tk-link" href="/reviewer/applications">
            Open the applications
          </Link>
        </p>
      </section>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="audio-title">
        <div className={styles.panelHead}>
          <h2 id="audio-title" className={styles.h2}>
            Audio in lessons
          </h2>
          <p className={styles.caption}>Verified lesson items that play audio, by what learners hear: native first, then an approved synthetic voice.</p>
        </div>
        <div className={styles.scroll} role="region" aria-labelledby="audio-caption" tabIndex={0}>
          <table className={styles.table}>
            <caption id="audio-caption">Audio coverage of verified items</caption>
            <thead>
              <tr>
                <th scope="col">Language</th>
                <th scope="col" className={styles.num}>
                  Items with audio
                </th>
                <th scope="col" className={styles.num}>
                  Native recording
                </th>
                <th scope="col" className={styles.num}>
                  Synthetic voice
                </th>
                <th scope="col" className={styles.num}>
                  No clip yet
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((l) => (
                <tr key={l.code}>
                  <th scope="row">{l.name}</th>
                  <N n={l.audio.needs_audio} />
                  <N n={l.audio.native} />
                  <N n={l.audio.synthetic} />
                  <N n={l.audio.none} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className={styles.caption}>
          <Link className="tk-link" href="/reviewer/audio">
            Open the Needs audio queue
          </Link>{" "}
          ·{" "}
          <Link className="tk-link" href="/admin/audio">
            Clips and transcoding
          </Link>
        </p>
      </section>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="ops-title">
        <h2 id="ops-title" className={styles.h2}>
          Operations
        </h2>
        {status === null ? (
          <p className={styles.muted}>The status service didn&apos;t answer. Reload to try again.</p>
        ) : (
          <dl className={styles.facts}>
            <div>
              <dt>Deployed commit</dt>
              <dd>
                {status.git_sha ? (
                  <a className="tk-link tk-mono" href={`${REPO_URL}/commit/${status.git_sha}`}>
                    {shortSha(status.git_sha)}
                  </a>
                ) : (
                  <span className={styles.muted}>Not deployed by the workflow (no TAG)</span>
                )}{" "}
                · API {status.version} · {status.env}
              </dd>
            </div>
            <div>
              <dt>Database migration</dt>
              <dd className="tk-mono">{status.migration ?? "Unknown"}</dd>
            </div>
            <div>
              <dt>Newest eval run</dt>
              <dd>
                {status.latest_eval_run ? (
                  <>
                    <Link className="tk-link tk-mono" href="/quality">
                      {status.latest_eval_run.id}
                    </Link>{" "}
                    · {day(status.latest_eval_run.created_at)}
                  </>
                ) : (
                  <span className={styles.muted}>None imported yet</span>
                )}
              </dd>
            </div>
            <div>
              <dt>Newest word probe</dt>
              <dd>
                {status.latest_probe_run ? (
                  <>
                    <span className="tk-mono">{status.latest_probe_run.id}</span> · {status.latest_probe_run.model} · {day(status.latest_probe_run.created_at)}
                  </>
                ) : (
                  <span className={styles.muted}>None imported yet</span>
                )}
              </dd>
            </div>
            <div>
              <dt>{JOB_LABEL.backup}</dt>
              <JobFact job={job("backup")} staleAfter={staleAfter} href={BACKUPS_DOC_URL} linkText="Backups in docs/11" />
            </div>
            <div>
              <dt>{JOB_LABEL.export}</dt>
              <JobFact job={job("export")} staleAfter={staleAfter} href={EXPORT_WORKFLOW_URL} linkText="See the Export reviews runs on GitHub" />
            </div>
            <div>
              <dt>Deploys</dt>
              <dd>
                <a className="tk-link" href={DEPLOY_WORKFLOW_URL}>
                  Deploy staging runs on GitHub
                </a>
              </dd>
            </div>
          </dl>
        )}
      </section>
    </>
  );
}
