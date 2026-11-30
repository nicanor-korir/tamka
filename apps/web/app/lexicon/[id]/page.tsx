import { AudioSourceLabel, Banner, Icon, Sidebar, TabBar, Tag } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { PlayButton } from "@/components/audio/PlayButton";
import { Logo } from "@/components/Logo";
import { ReportButton, TrustInfo } from "@/components/trust/TrustInfo";
import { apiGet } from "@/lib/api-server";
import { FALLBACK_LANGUAGES, langTagFor, type Language } from "@/lib/languages";
import { appNav } from "@/lib/learn/nav";
import { REVIEW_SIGNUP_LANGS, helpReviewCopy, reviewerJoinHref } from "@/lib/reviewers";
import { cardTags, verifiedLine, type WordDetail } from "@/lib/lexicon/types";
import { badgeStatus } from "@/lib/trust/types";
import lexicon from "../lexicon.module.css";
import styles from "./word.module.css";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Word");

const STRENGTH = {
  strong: { label: "Strong", tone: "leaf" },
  fading: { label: "Fading", tone: "amber" },
  weak: { label: "Weak", tone: "clay" },
} as const;

/**
 * /lexicon/[id], the word page (design pass item 11): audio, gloss, examples from verified items,
 * the lessons that teach it, the learner's memory strength (their FSRS card, guest or user) and
 * Report. Server-rendered from GET /v1/lexicon/{id} with the session forwarded.
 */
export default async function WordPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const [res, languagesRes] = await Promise.all([
    apiGet<WordDetail>(`/v1/lexicon/${encodeURIComponent(id)}`, { session: true }),
    apiGet<Language[]>("/v1/languages", { revalidate: 3600 }),
  ]);
  if (!res.ok && res.status === 404) notFound();
  const nav = appNav("lexicon", 0);
  const languages = languagesRes.ok ? languagesRes.data : FALLBACK_LANGUAGES;

  return (
    <div className={lexicon.layout}>
      <header className={lexicon.sidebar}>
        <Logo size="sm" />
        <Sidebar items={nav.sidebar} label="App" />
      </header>

      <main id="main" className={`${lexicon.main} ${styles.main}`}>
        <Link className={`tk-link ${styles.back}`} href="/lexicon">
          <Icon name="chevron-left" />
          Lexicon
        </Link>
        {res.ok ? <Word detail={res.data} languageName={languages.find((l) => l.code === res.data.word.lang)?.name ?? res.data.word.lang} /> : <LoadError />}
      </main>

      <div className={lexicon.tabbar}>
        <TabBar items={nav.tabs} label="Tabs" />
      </div>
    </div>
  );
}

function Word({ detail, languageName }: { detail: WordDetail; languageName: string }) {
  const { word, examples, lessons, memory } = detail;
  const tag = langTagFor(word.lang);
  const trust = badgeStatus(word.trust);
  const report = detail.report_item_id
    ? { itemId: detail.report_item_id, text: word.text, textLang: tag, gloss: word.gloss_en, trust, lang: word.lang }
    : undefined;

  return (
    <>
      <section className={`tk-card ${styles.hero}`} aria-labelledby="word-title">
        <div className={styles.titleRow}>
          <h1 id="word-title" className={styles.term} lang={tag}>
            {word.text}
          </h1>
          <span className={styles.audio}>
            {word.audio_url && word.audio_source === "synthetic" ? <AudioSourceLabel source="synthetic" /> : null}
            <PlayButton url={word.audio_url} text={word.text} source={word.audio_source} />
          </span>
        </div>
        <p className={styles.gloss}>{word.gloss_en}</p>
        <div className={styles.meta}>
          {cardTags(word, languageName).map((t) => (
            <Tag key={t}>{t}</Tag>
          ))}
          {word.pos ? <Tag>{word.pos}</Tag> : null}
          <TrustInfo
            status={trust}
            label={trust === "verified" ? verifiedLine(word.checked_by) : undefined}
            origin={word.origin}
            checkedBy={word.checked_by}
            report={report}
          />
        </div>
      </section>

      <div className={styles.columns}>
        <section className={`tk-card ${styles.panel}`} aria-labelledby="examples-title">
          <h2 id="examples-title" className={styles.h2}>
            In use
          </h2>
          {examples.length > 0 ? (
            <ul className={styles.list}>
              {examples.map((e) => (
                <li key={e.item_id}>
                  <span className={styles.example} lang={tag}>
                    {e.text}
                  </span>
                  {e.gloss_en ? <span className={styles.muted}>“{e.gloss_en}”</span> : null}
                </li>
              ))}
            </ul>
          ) : (
            <p className={styles.muted}>No verified example sentences with this word yet.</p>
          )}
        </section>

        <section className={`tk-card ${styles.panel}`} aria-labelledby="lessons-title">
          <h2 id="lessons-title" className={styles.h2}>
            Taught in
          </h2>
          {lessons.length > 0 ? (
            <ul className={styles.list}>
              {lessons.map((l) => (
                <li key={l.id}>
                  <Link className="tk-link" href={`/lesson/${encodeURIComponent(l.id)}`}>
                    {l.title}
                  </Link>
                  <span className={styles.muted}>{l.unit_title}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className={styles.muted}>No lesson teaches this word yet.</p>
          )}
        </section>

        <section className={`tk-card ${styles.panel}`} aria-labelledby="memory-title">
          <h2 id="memory-title" className={styles.h2}>
            Your memory
          </h2>
          {memory ? (
            <>
              <p className={styles.strength} data-strength={memory.strength}>
                {STRENGTH[memory.strength].label}
                <span className={styles.muted}> · {Math.round(memory.retrievability * 100)}% chance you&apos;d recall it now</span>
              </p>
              <div className="tk-bar" role="img" aria-label={`Memory strength ${Math.round(memory.retrievability * 100)}%`}>
                <span className={styles.bar} data-tone={STRENGTH[memory.strength].tone} style={{ width: `${Math.round(memory.retrievability * 100)}%` }} />
              </div>
            </>
          ) : (
            <p className={styles.muted}>You haven&apos;t practised this word yet. Finish a lesson that teaches it and it starts here.</p>
          )}
        </section>
      </div>

      {report ? (
        <p className={styles.report}>
          Something wrong with this word? <ReportButton target={report} />
        </p>
      ) : (
        <p className={`${styles.report} ${styles.muted}`}>Something wrong with this word? Use “Report a problem” on a lesson that uses it.</p>
      )}
      {REVIEW_SIGNUP_LANGS.includes(word.lang) ? (
        <p className={styles.report}>
          <Link className={`tk-link ${styles.helpReview}`} href={reviewerJoinHref(word.lang)}>
            {helpReviewCopy(languageName)}
          </Link>
        </p>
      ) : null}
      {detail.credits?.map((credit) => (
        <p key={credit} className={styles.muted}>
          {credit}
        </p>
      ))}
    </>
  );
}

function LoadError() {
  return <Banner tone="error">The lexicon isn&apos;t answering right now. Try again in a moment.</Banner>;
}
