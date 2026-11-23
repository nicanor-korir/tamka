"use client";

import { AudioSourceLabel, Banner, WordCard } from "@tamka/ui";
import Link from "next/link";
import { useRef, useState } from "react";
import { PlayButton } from "@/components/audio/PlayButton";
import { TrustInfo } from "@/components/trust/TrustInfo";
import { getJson } from "@/lib/api/client";
import { langTagFor } from "@/lib/languages";
import { apiPath, cardTags, groupByLanguage, pageHref, wordCount, wordHref, type LexiconEntry, type LexiconPage, type LexiconQuery } from "@/lib/lexicon/types";
import { verifiedLine } from "@/lib/trust/provenance";
import { badgeStatus } from "@/lib/trust/types";
import styles from "./lexicon.module.css";

export interface LexiconResultsProps {
  query: LexiconQuery;
  initial: LexiconPage;
  /** Language code → name, for the card tags and group headers. */
  names: Record<string, string>;
  /** This render started from a ?cursor= page (no-JS Load more). */
  paged?: boolean;
}

/**
 * The word card grid with Load more (`next_cursor`). Server-rendered first page; more pages append
 * in place. With "All languages" the cards are grouped by language under a header with its count
 * (design pass item 12). Every card plays its clip or says "No audio yet" (item 9), shows one
 * verified example when there is one and opens the word page (item 11).
 */
export function LexiconResults({ query, initial, names, paged = false }: LexiconResultsProps) {
  const [items, setItems] = useState<LexiconEntry[]>(initial.items);
  const [cursor, setCursor] = useState<string | null>(initial.next_cursor);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const resultsRef = useRef<HTMLElement>(null);

  const loadMore = async () => {
    if (!cursor || loading) return;
    setLoading(true);
    setError(null);
    const before = items.length;
    try {
      const next = await getJson<LexiconPage>(apiPath(query, cursor));
      setItems((prev) => [...prev, ...next.items.filter((n) => !prev.some((p) => p.id === n.id))]);
      setCursor(next.next_cursor);
      // Move focus to the first new card's link, so keyboard users carry on from there.
      requestAnimationFrame(() => resultsRef.current?.querySelector<HTMLElement>(`[data-index="${before}"] a, [data-index="${before}"] button`)?.focus());
    } catch {
      setError("We couldn't load more words. Try again.");
    } finally {
      setLoading(false);
    }
  };

  const count = items.length;
  const summary =
    count === 0
      ? query.q
        ? `No words match “${query.q}”.`
        : "No words here yet."
      : `${wordCount(count, initial.total, cursor !== null)}${query.q ? ` for “${query.q}”` : ""}`;

  const card = (entry: LexiconEntry, index: number) => <Card key={entry.id} entry={entry} index={index} languageName={names[entry.lang] ?? entry.lang} />;
  // Without a search, the per-language count is the whole lexicon's (words_by_lang); with one, the matches shown.
  const groupCount = (lang: string, shown: number) => (!query.q && initial.words_by_lang?.[lang] !== undefined ? initial.words_by_lang[lang]! : shown);

  return (
    <section ref={resultsRef} aria-label="Words" className={styles.results}>
      <p className={styles.count} role="status">
        {summary}
      </p>
      {count === 0 && query.q ? <p className={styles.empty}>Try the English meaning, or fewer letters. Accents and tildes don&apos;t matter.</p> : null}
      {query.lang ? (
        <ul className={styles.grid}>{items.map(card)}</ul>
      ) : (
        groupByLanguage(items).map((group) => {
          const n = groupCount(group.lang, group.items.length);
          return (
            <section key={group.lang} className={styles.group} aria-labelledby={`group-${group.lang}`}>
              <h2 id={`group-${group.lang}`} className={styles.groupTitle}>
                {names[group.lang] ?? group.lang}{" "}
                <span className={styles.groupCount}>
                  {n} {n === 1 ? "word" : "words"}
                </span>
              </h2>
              <ul className={styles.grid}>{group.items.map(({ entry, index }) => card(entry, index))}</ul>
            </section>
          );
        })
      )}
      {error ? <Banner tone="error">{error}</Banner> : null}
      {cursor ? (
        <Link
          className={`tk-btn ${styles.more}`}
          href={pageHref(query, { cursor })}
          scroll={false}
          aria-disabled={loading || undefined}
          onClick={(e) => {
            e.preventDefault();
            void loadMore();
          }}
        >
          {loading ? "Loading…" : "Load more"}
        </Link>
      ) : null}
      {paged ? (
        <Link className="tk-link" href={pageHref(query)}>
          Back to the first page
        </Link>
      ) : null}
    </section>
  );
}

function Card({ entry, index, languageName }: { entry: LexiconEntry; index: number; languageName: string }) {
  const tag = langTagFor(entry.lang);
  const trust = badgeStatus(entry.trust);
  const example = entry.example;
  return (
    <li className={styles.cell} data-index={index}>
      <WordCard
        term={entry.text}
        lang={tag}
        gloss={entry.gloss_en}
        tags={cardTags(entry, languageName)}
        trust={trust}
        href={wordHref(entry.id)}
        audio={
          <span className={styles.audio}>
            {entry.audio_url && entry.audio_source === "synthetic" ? <AudioSourceLabel source="synthetic" /> : null}
            <PlayButton url={entry.audio_url} text={entry.text} source={entry.audio_source} />
          </span>
        }
        badge={
          <TrustInfo
            status={trust}
            label={trust === "verified" ? verifiedLine(entry.checked_by) : undefined}
            origin={entry.origin}
            checkedBy={entry.checked_by}
            noReportNote="Something wrong with this word? Open it and use “Report a problem”, and a reviewer will check."
          />
        }
        details={
          entry.pos ? (
            <details className={styles.pos}>
              <summary>
                Details<span className="visually-hidden"> for {entry.text}</span>
              </summary>
              <dl>
                <dt>Part of speech</dt>
                <dd>{entry.pos}</dd>
              </dl>
            </details>
          ) : undefined
        }
        example={
          example ? (
            <>
              <span className={styles.exampleText}>{example.text}</span>
              {example.gloss_en ? <span lang="en"> · “{example.gloss_en}”</span> : null}
            </>
          ) : undefined
        }
      />
    </li>
  );
}
