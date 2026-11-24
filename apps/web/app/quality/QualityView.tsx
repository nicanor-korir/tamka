import Link from "next/link";
import type { ReactNode } from "react";
import { Logo } from "@/components/Logo";
import { langColorStyle } from "@/lib/languages";
import { languageName } from "@/lib/lesson/language";
import { REVIEW_SIGNUP_LANGS, helpReviewCopy, reviewerJoinHref } from "@/lib/reviewers";
import { SPLIT_LABEL, direction, fmt1, leaderboard, percent, runDate, showPreviewBanner, systemLabel, type LeaderRow } from "@/lib/quality/format";
import type { AutoCheckMisses, CandidateRejection, CandidateRun, FullRun, HeldoutResult, Quality, Split, WordProbe } from "@/lib/quality/types";
import { rejectReasonLabel, wordReasonLabel } from "@/lib/trust/wordReasons";
import styles from "./quality.module.css";

const LANG_NAME: Record<string, string> = { sw: "Kiswahili", ki: "Gĩkũyũ", "kln-nandi": "Nandi", kln: "Kalenjin (dialect not recorded)", en: "English" };

/**
 * /quality (M6-03; design: Model quality (public)). Server-rendered and public. Every number comes
 * from the latest imported eval run or from live tables; metrics not measured yet say "Not measured
 * yet" in muted text. Speech recognition (v2) and the memory model (v3) panels are not in the MVP.
 */
export function QualityView({ quality, run }: { quality: Quality; run: FullRun | null }) {
  const { latest, kpis } = quality;
  // P6: public held-out results come from their own newest runs (`public_heldout`), so a later
  // smoke-only run doesn't hide them; older APIs only have the latest run's.
  const heldout = quality.public_heldout;
  const fromLatest = heldout ? latest.results.filter((r) => r.split !== "public-heldout") : latest.results;
  const rows = leaderboard([...fromLatest, ...(heldout ?? [])], latest.routes);
  const splits = [...new Set(rows.map((r) => r.split))];
  const names = Object.fromEntries(quality.reviewers.map((r) => [r.lang, r.name]));
  const unsupported = rows.filter((r) => r.status === "unsupported");
  const lookups = rows.filter((r) => r.lookup && r.status === "ok");
  const smokeOnly = splits.length > 0 && splits.every((s) => s === "smoke");
  const smallest = rows.length ? Math.min(...rows.map((r) => r.n)) : 0;
  const largest = rows.length ? Math.max(...rows.map((r) => r.n)) : 0;
  // No route at all: one note under the tables instead of a Router cell on every row.
  const routed = latest.routes.length > 0;

  return (
    <div className={styles.page}>
      <header className={styles.top}>
        <div className={styles.brand}>
          <Logo size="sm" />
          <span className="tk-tag">Model quality</span>
        </div>
        <nav aria-label="Page" className={styles.links}>
          <Link className={styles.method} href="/learn">
            Back to Tamka
          </Link>
          <a className={styles.method} href="#how-we-measure">
            Methodology
          </a>
        </nav>
      </header>

      <main id="main" className={styles.main}>
        <section className={styles.hero} aria-labelledby="quality-title">
          <h1 id="quality-title" className={styles.title}>
            Model quality, in the open.
          </h1>
          <p className={styles.lede}>
            Which model translates each Kenyan language best, measured on frozen test sets and checked by native speakers. The lesson router uses these numbers to
            pick a model per language once real benchmarks exist.
          </p>
          <ul className={styles.tags} aria-label="About this page">
            {latest.run ? (
              <li className="tk-tag">
                Run <span className="tk-mono">{latest.run.id}</span> · {runDate(latest.run.created_at)}
              </li>
            ) : (
              <li className="tk-tag">No eval run yet</li>
            )}
            {showPreviewBanner(quality) ? <li className={styles.preview}>Layout preview: values fill from the eval harness</li> : null}
          </ul>
        </section>

        <section aria-label="Content quality" className={styles.kpis}>
          <Kpi label="Items native-verified" value={String(kpis.verified_items)} note={`across ${kpis.verified_languages} ${kpis.verified_languages === 1 ? "language" : "languages"}`} />
          <Kpi label="Reviewer agreement" value={kpis.reviewer_agreement_kappa === null ? null : `κ ${kpis.reviewer_agreement_kappa.toFixed(2)}`} note="two reviewers, same item" />
          <Kpi label="Caught by auto-checks" value={percent(kpis.auto_check_reject_share)} note="of bad drafts, caught before review" />
          <Kpi label="Reported by learners" value={percent(kpis.reported_share_30d)} note="of verified items, last 30 days" />
        </section>

        <section className={`tk-card ${styles.panel}`} aria-labelledby="translation-title">
          <div className={styles.panelHead}>
            <h2 id="translation-title" className={styles.h2}>
              Translation
            </h2>
            <p className={styles.caption}>chrF++ (0–100, higher is better) with a 95% bootstrap interval · exact match · adequacy rated 1–5 by native speakers</p>
          </div>
          {rows.length === 0 ? (
            <p className={styles.empty}>No eval run has been imported yet. Results appear here after the first run of the eval harness.</p>
          ) : (
            splits.map((split) => (
              <Leaderboard
                key={split}
                split={split}
                rows={rows.filter((r) => r.split === split)}
                names={names}
                routed={routed}
                note={split === "public-heldout" ? <HeldoutNote results={heldout ?? []} /> : null}
              />
            ))
          )}
          {rows.length > 0 && !routed ? (
            <p className={styles.footnote} data-no-route>
              No model is routed yet: routes are picked only from clean or public held-out sets.
            </p>
          ) : null}
          {lookups.length ? (
            <p className={styles.footnote}>
              <span aria-hidden="true">* </span>
              These references are entries in the lexicon the system reads, so the score shows a lookup, not translation skill.
            </p>
          ) : null}
        </section>

        <AutoCheckMissesPanel misses={quality.auto_check_misses ?? null} />

        <CandidateWordsPanel rows={quality.candidate_rejection ?? []} />

        <WordProbePanel rows={quality.word_probe ?? []} runs={quality.candidate_runs ?? []} />

        <section className={`tk-card ${styles.panel}`} aria-labelledby="reviewers-title">
          <div className={styles.panelHead}>
            <h2 id="reviewers-title" className={styles.h2}>
              Native reviewers
            </h2>
            <p className={styles.caption}>
              People who approve content per language, and the lesson items they have verified. A lead reviewer&apos;s approval counts as two.
            </p>
          </div>
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Language</th>
                <th scope="col" className={styles.num}>
                  Lead reviewers
                </th>
                <th scope="col" className={styles.num}>
                  Reviewers
                </th>
                <th scope="col" className={styles.num}>
                  Verified items
                </th>
              </tr>
            </thead>
            <tbody>
              {quality.reviewers.map((r) => (
                <tr key={r.lang}>
                  <th scope="row">
                    <LangChip code={r.lang} name={r.name} />
                  </th>
                  <td className={`${styles.num} tk-mono`}>{r.lead}</td>
                  <td className={`${styles.num} tk-mono`}>{r.regular}</td>
                  <td className={`${styles.num} tk-mono`}>{r.verified_items ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <ul className={styles.joinLinks} aria-label="Offer to review a language">
            {REVIEW_SIGNUP_LANGS.map((code) => (
              <li key={code}>
                <Link className={`tk-link ${styles.joinLink}`} href={reviewerJoinHref(code)}>
                  {helpReviewCopy(languageName(code))}
                </Link>
              </li>
            ))}
          </ul>
        </section>

        <div className={styles.bottom}>
          <section className={styles.limits} aria-labelledby="limits-title">
            <h2 id="limits-title" className={styles.h2}>
              Known limits
            </h2>
            <ul>
              {smokeOnly ? (
                <li>
                  Only smoke sets exist so far ({smallest === largest ? smallest : `${smallest}–${largest}`} phrases per language pair). They prove the harness runs
                  end to end; they are not a benchmark.
                </li>
              ) : null}
              {lookups.length ? <li>Smoke-set references come from the same verified lexicon that the dictionary baseline and the LLM read, so those scores are lookups.</li> : null}
              {rows.some((r) => r.split === "public-heldout") ? (
                <li>
                  The public held-out set comes from a published corpus, so models may have seen it during training and its scores may be too high. Its Kalenjin
                  dialect isn&apos;t recorded, so it isn&apos;t a Nandi score.
                </li>
              ) : null}
              {unsupported.length ? (
                <li>
                  {[...new Set(unsupported.map((r) => systemLabel(r.system)))].join(", ")} can&apos;t translate{" "}
                  {[...new Set(unsupported.map((r) => direction(r.pair)))].join(", ")}, so it is marked not supported rather than scored.
                </li>
              ) : null}
              <li>Adequacy ratings by native speakers start with eval v1.1; until then the column is empty.</li>
              <li>Sheng and Kenyan English have no test sets yet.</li>
            </ul>
          </section>

          <section id="how-we-measure" className={`tk-card ${styles.panel}`} aria-labelledby="how-title">
            <h2 id="how-title" className={styles.h2}>
              How we measure
            </h2>
            <p>
              Test sets are frozen: their SHA-256 hashes are committed, and the harness refuses to run on a changed set. Every run is immutable and records the code
              version, the model revisions, the prompts and the hardware.
            </p>
            <p>
              chrF++ compares characters and word pairs, so it handles long words and diacritics better than BLEU. Exact match keeps diacritics: &ldquo;ĩ&rdquo; and
              &ldquo;i&rdquo; are different letters. Intervals come from 1,000 bootstrap resamples. A system that can&apos;t translate a language pair is marked not
              supported, never scored 0.
            </p>
            {run ? <RunDetails run={run} /> : null}
          </section>
        </div>
      </main>
    </div>
  );
}

const rejectLabel = rejectReasonLabel;

/**
 * M8-06: what reviewers rejected among generated drafts that passed every automatic check, by
 * reason. Reviewer-only reasons (agreement/grammar) are judgments no automatic check makes, so
 * they are tagged: they are what the checks miss by design.
 */
function AutoCheckMissesPanel({ misses }: { misses: AutoCheckMisses | null }) {
  const reviewerOnly = misses?.reasons.filter((r) => r.reviewer_only).reduce((n, r) => n + r.drafts, 0) ?? 0;
  return (
    <section className={`tk-card ${styles.panel}`} aria-labelledby="misses-title" data-auto-check-misses>
      <div className={styles.panelHead}>
        <h2 id="misses-title" className={styles.h2}>
          What the auto-checks miss
        </h2>
        <p className={styles.caption}>
          Generated drafts that passed every automatic check, then went to native reviewers: why reviewers still rejected them. Reasons tagged reviewer-only, such as
          agreement and grammar in a sentence, are judgments no automatic check makes.
        </p>
      </div>
      {misses === null ? (
        <div>
          <p className={styles.notMeasured}>Not measured yet</p>
          <p className={styles.empty}>This fills in once native reviewers have decided on at least 50 generated drafts.</p>
        </div>
      ) : (
        <>
          <p>
            Of <span className="tk-mono">{misses.reviewed}</span> reviewed drafts that passed every check, reviewers rejected <span className="tk-mono">{misses.rejected}</span>{" "}
            and corrected <span className="tk-mono">{misses.edited}</span>.
            {reviewerOnly > 0 ? (
              <>
                {" "}
                <strong>
                  <span className="tk-mono">{reviewerOnly}</span> {reviewerOnly === 1 ? "rejection names" : "rejections name"} a reviewer-only reason.
                </strong>
              </>
            ) : null}
          </p>
          {misses.reasons.length === 0 ? (
            <p className={styles.empty}>No reject reasons recorded on these drafts.</p>
          ) : (
            <div className={styles.scroll} role="region" aria-label="Reject reasons on drafts that passed every check" tabIndex={0}>
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th scope="col">Reason</th>
                    <th scope="col" className={styles.num}>
                      Drafts
                    </th>
                    <th scope="col" className={styles.num}>
                      Of reviewed
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {misses.reasons.map((r) => (
                    <tr key={r.reason} data-reviewer-only={r.reviewer_only ? "" : undefined}>
                      <th scope="row">
                        {rejectLabel(r.reason)}
                        {r.reviewer_only ? <span className={`tk-tag ${styles.onlyTag}`}>Reviewer-only</span> : null}
                      </th>
                      <td className={`${styles.num} tk-mono`}>{r.drafts}</td>
                      <td className={`${styles.num} tk-mono`}>{percent(r.share) ?? "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {misses.rejected_without_reason > 0 ? (
            <p className={styles.footnote}>
              {misses.rejected_without_reason} {misses.rejected_without_reason === 1 ? "rejection has" : "rejections have"} no reason code.
            </p>
          ) : null}
        </>
      )}
    </section>
  );
}

/**
 * P3: AI candidate words (a cheap model proposes everyday words per topic; native reviewers decide
 * each one). Per language: the share reviewers rejected or had to correct (a corrected word counts
 * against the AI, owner decision 2026-11-24), with n and a 95% Wilson interval, only once 50 words
 * of the language are decided; before that "Not measured yet" and how many are decided. Then why
 * reviewers rejected them, for each measured language.
 */
function CandidateWordsPanel({ rows }: { rows: CandidateRejection[] }) {
  const measured = rows.filter((r) => r.rejection_rate !== null);
  return (
    <section className={`tk-card ${styles.panel}`} aria-labelledby="candidates-title" data-candidate-rejection>
      <div className={styles.panelHead}>
        <h2 id="candidates-title" className={styles.h2}>
          AI-proposed words
        </h2>
        <p className={styles.caption}>
          A low-cost AI model proposes everyday words for each course topic, and native reviewers check every one before learners see it. How often reviewers had to
          reject or correct them, per language, with a 95% interval: a word that needed fixing counts against the AI too. A rate appears once reviewers have decided
          on 50 words in that language.
        </p>
      </div>
      {rows.length === 0 ? (
        <p className={styles.empty}>No AI-proposed words yet.</p>
      ) : (
        <div className={styles.scroll} role="region" aria-label="AI-proposed words rejected or corrected" tabIndex={0}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Language</th>
                <th scope="col" className={styles.num}>
                  Decided (n)
                </th>
                <th scope="col" className={styles.num}>
                  Rejected
                </th>
                <th scope="col" className={styles.num}>
                  Corrected
                </th>
                <th scope="col" className={styles.num}>
                  Rejected or corrected
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.lang}>
                  <th scope="row">
                    <LangChip code={r.lang} name={r.name} />
                  </th>
                  {r.rejection_rate === null ? (
                    <>
                      <td className={`${styles.num} tk-mono`}>
                        {r.decided} <span className={styles.muted}>of {r.min_decided}</span>
                      </td>
                      <td className={`${styles.num} ${styles.muted}`}>–</td>
                      <td className={`${styles.num} ${styles.muted}`}>–</td>
                      <td className={`${styles.num} ${styles.muted}`}>Not measured yet</td>
                    </>
                  ) : (
                    <>
                      <td className={`${styles.num} tk-mono`}>{r.decided}</td>
                      <td className={`${styles.num} tk-mono`}>{r.rejected}</td>
                      <td className={`${styles.num} tk-mono`}>{r.corrected}</td>
                      <td className={`${styles.num} tk-mono`}>
                        {percent(r.rejection_rate)}
                        {r.ci ? (
                          <span className={styles.ci}>
                            <span className="visually-hidden">95% interval </span>
                            {percent(r.ci[0])}–{percent(r.ci[1])}
                          </span>
                        ) : null}
                      </td>
                    </>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {measured.map((r) => (
        <div key={r.lang} className={styles.split} data-candidate-reasons={r.lang}>
          <h3 className={styles.h3}>Why reviewers rejected {r.name} words</h3>
          {r.reasons.length === 0 ? (
            <p className={styles.empty}>No reject reasons recorded.</p>
          ) : (
            <div className={styles.scroll} role="region" aria-label={`Reject reasons for AI-proposed ${r.name} words`} tabIndex={0}>
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th scope="col">Reason</th>
                    <th scope="col" className={styles.num}>
                      Words
                    </th>
                    <th scope="col" className={styles.num}>
                      Of rejected
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {r.reasons.map((x) => (
                    <tr key={x.reason}>
                      <th scope="row">{wordReasonLabel(x.reason)}</th>
                      <td className={`${styles.num} tk-mono`}>{x.words}</td>
                      <td className={`${styles.num} tk-mono`}>{percent(x.share) ?? "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {r.rejected_without_reason ? (
            <p className={styles.footnote}>
              {r.rejected_without_reason} {r.rejected_without_reason === 1 ? "rejected word has" : "rejected words have"} no reason code.
            </p>
          ) : null}
        </div>
      ))}
    </section>
  );
}

function Kpi({ label, value, note }: { label: string; value: string | null; note: string }) {
  return (
    <div className={`tk-card ${styles.kpi}`}>
      <p className={styles.kpiLabel}>{label}</p>
      {value === null ? <p className={styles.notMeasured}>Not measured yet</p> : <p className={`${styles.kpiValue} tk-mono`}>{value}</p>}
      <p className={styles.kpiNote}>{note}</p>
    </div>
  );
}

function LangChip({ code, name }: { code: string; name: string }) {
  return (
    <span className={`tk-lang ${styles.chip}`} style={langColorStyle(code)}>
      <i aria-hidden="true" />
      {name}
    </span>
  );
}

/**
 * P6: under the public held-out heading: the contamination caveat (the set is published, so the
 * models may have seen it) and the run(s) the rows come from.
 */
function HeldoutNote({ results }: { results: HeldoutResult[] }) {
  const runs = [...new Map(results.map((r) => [r.run_id, r.run_created_at])).entries()];
  return (
    <p className={`${styles.caption} ${styles.caveat}`} data-heldout-caveat>
      <strong>Public data: models may have seen it.</strong> Sentences from a published corpus (CC BY 4.0), never used for training here, so scores may be too
      high; the Kalenjin dialect isn&apos;t recorded.
      {runs.length ? (
        <>
          {" "}
          {runs.length === 1 ? "Run" : "Runs"}{" "}
          {runs.map(([id, at], i) => (
            <span key={id}>
              {i ? ", " : ""}
              <span className="tk-mono">{id}</span> ({runDate(at)})
            </span>
          ))}
          .
        </>
      ) : null}
    </p>
  );
}

const VERDICT_LABEL: Record<string, string> = { correct: "Correct", partial: "Partly right", wrong: "Wrong", abstained: "Said “I don’t know”" };

/**
 * P6: does the AI know the words we teach? For each native-verified word, the model is asked what
 * it means in English (the meaning is never shown) and its answer is scored against the verified
 * meaning with fixed rules, no AI judge. Counts always; shares with a 95% Wilson interval from
 * `min_n` words (20 for now; the API's single setting, to be raised to `target_n`, 100). Below:
 * the candidate-word runs, where a model proposing nothing for a topic is the same finding seen
 * from the other side.
 */
function WordProbePanel({ rows, runs }: { rows: WordProbe[]; runs: CandidateRun[] }) {
  const models = [...new Set(rows.map((r) => r.model).filter((m): m is string => Boolean(m)))];
  const bar = rows[0]; // every row carries the same min_n and target_n
  return (
    <section className={`tk-card ${styles.panel}`} aria-labelledby="probe-title" data-word-probe>
      <div className={styles.panelHead}>
        <h2 id="probe-title" className={styles.h2}>
          Does the AI know the words?
        </h2>
        <p className={styles.caption}>
          For every native-verified word, we ask the AI model what it means in English, without showing the meaning, and score its answer against the verified
          meaning with fixed rules (no AI judge). Saying &ldquo;I don&apos;t know&rdquo; is allowed and counted on its own.
          {bar
            ? ` Shares and a 95% interval appear once ${bar.min_n} words of a language are probed${
                bar.target_n > bar.min_n ? ` (for now: we will raise this to ${bar.target_n} as more words are verified)` : ""
              }.`
            : null}
        </p>
      </div>
      {rows.length === 0 ? (
        <p className={styles.empty}>No probe has run yet.</p>
      ) : (
        <div className={styles.scroll} role="region" aria-label="Word knowledge per language" tabIndex={0}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Language</th>
                <th scope="col" className={styles.num}>
                  Words (n)
                </th>
                {rows[0]!.verdicts.map((v) => (
                  <th key={v.verdict} scope="col" className={styles.num}>
                    {VERDICT_LABEL[v.verdict] ?? v.verdict}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.lang}>
                  <th scope="row">
                    <LangChip code={r.lang} name={r.name} />
                  </th>
                  {r.run_id === null ? (
                    <td className={`${styles.num} ${styles.muted}`} colSpan={1 + r.verdicts.length}>
                      Not measured yet
                    </td>
                  ) : (
                    <>
                      <td className={`${styles.num} tk-mono`}>
                        {r.n}
                        {r.measured ? null : <span className={styles.muted}> of {r.min_n}</span>}
                      </td>
                      {r.verdicts.map((v) => (
                        <td key={v.verdict} className={`${styles.num} tk-mono`}>
                          {v.words}
                          {v.share !== null ? <span className={styles.share}> · {percent(v.share)}</span> : null}
                          {v.ci ? (
                            <span className={styles.ci}>
                              <span className="visually-hidden">95% interval </span>
                              {percent(v.ci[0])}–{percent(v.ci[1])}
                            </span>
                          ) : null}
                        </td>
                      ))}
                    </>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {bar && rows.some((r) => r.run_id !== null && !r.measured) ? (
        <p className={styles.footnote}>{`Fewer than ${bar.min_n} words probed: counts only, no share yet.`}</p>
      ) : null}
      {models.length ? (
        <p className={styles.footnote}>
          Model <span className="tk-mono">{models.join(", ")}</span>
          {rows
            .filter((r) => r.run_id)
            .map((r) => (
              <span key={r.lang}>
                {" "}
                · {r.name}: run <span className="tk-mono">{r.run_id}</span>
                {r.created_at ? ` (${runDate(r.created_at)})` : ""}
              </span>
            ))}
        </p>
      ) : null}
      {runs.length ? (
        <div className={styles.split} data-candidate-runs>
          <h3 className={styles.h3}>Words the AI proposed per topic</h3>
          <ul className={styles.runs}>
            {runs.map((r) => (
              <li key={r.run_id}>
                {r.name}, {r.topic}:{" "}
                <strong>
                  {r.proposed} {r.proposed === 1 ? "word" : "words"} proposed
                </strong>
                {r.model ? (
                  <>
                    {" "}
                    by <span className="tk-mono">{r.model}</span>
                  </>
                ) : null}
                {r.proposed === 0 ? " (it declined to propose any)" : ""} · run <span className="tk-mono">{r.run_id}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

function Leaderboard({
  split,
  rows,
  names,
  routed,
  note = null,
}: {
  split: Split;
  rows: LeaderRow[];
  names: Record<string, string>;
  routed: boolean;
  note?: ReactNode;
}) {
  return (
    <div className={styles.split}>
      <h3 className={styles.h3}>
        <span className={split === "clean" ? "tk-tag" : styles.splitTag}>{SPLIT_LABEL[split]}</span>
      </h3>
      {note}
      <div className={styles.scroll} role="region" aria-label={`Leaderboard: ${SPLIT_LABEL[split]}`} tabIndex={0}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th scope="col">Language</th>
              <th scope="col">Direction</th>
              <th scope="col">System</th>
              <th scope="col" className={styles.num}>
                n
              </th>
              <th scope="col" className={styles.num}>
                chrF++
              </th>
              <th scope="col" className={styles.num}>
                Exact
              </th>
              <th scope="col" className={styles.num}>
                Adequacy
              </th>
              {routed ? <th scope="col">Router</th> : null}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => {
              const first = i === 0 || rows[i - 1]!.lang !== r.lang;
              return (
                <tr key={r.key} className={first ? styles.groupStart : undefined}>
                  <td>{first ? <LangChip code={r.lang} name={names[r.lang] ?? LANG_NAME[r.lang] ?? r.lang} /> : null}</td>
                  <td className="tk-mono">{direction(r.pair)}</td>
                  <td>{systemLabel(r.system)}</td>
                  <td className={`${styles.num} tk-mono`}>{r.n}</td>
                  {r.status === "unsupported" ? (
                    <td className={styles.num} colSpan={2}>
                      Not supported
                    </td>
                  ) : (
                    <>
                      <td className={`${styles.num} tk-mono`}>
                        {r.chrf === null ? "–" : fmt1(r.chrf)}
                        {r.lookup ? (
                          <>
                            <span aria-hidden="true"> *</span>
                            <span className="visually-hidden"> (a lookup: see the note below)</span>
                          </>
                        ) : null}
                        {r.ci ? (
                          <span className={styles.ci}>
                            {fmt1(r.ci[0])}–{fmt1(r.ci[1])}
                          </span>
                        ) : null}
                      </td>
                      <td className={`${styles.num} tk-mono`}>{r.exact === null ? "–" : `${Math.round(r.exact)}%`}</td>
                    </>
                  )}
                  <td className={`${styles.num} ${styles.muted}`}>Not measured yet</td>
                  {routed ? (
                    <td>{r.picked ? <span className={styles.picked}>Picked</span> : <span className={styles.muted}>{split === "smoke" ? "No pick from smoke sets" : "—"}</span>}</td>
                  ) : null}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function RunDetails({ run }: { run: FullRun }) {
  const systems = Object.entries(run.config.systems ?? {});
  return (
    <dl className={styles.details}>
      <dt>Code</dt>
      <dd className="tk-mono">
        {run.run.git_sha.slice(0, 12)}
        {run.run.git_dirty ? " (uncommitted changes)" : ""}
      </dd>
      <dt>Test sets</dt>
      <dd className="tk-mono">manifest {run.run.sets_manifest_sha.slice(0, 12)}</dd>
      {systems.map(([id, s]) => (
        <div key={id} className={styles.detailRow}>
          <dt>{systemLabel(id)}</dt>
          <dd className="tk-mono">
            {[s.model, s.revision ? `rev ${s.revision.slice(0, 10)}` : null, s.cost?.spent_usd !== undefined ? `$${s.cost.spent_usd.toFixed(4)} spent` : null]
              .filter(Boolean)
              .join(" · ") || "no model"}
          </dd>
        </div>
      ))}
    </dl>
  );
}
