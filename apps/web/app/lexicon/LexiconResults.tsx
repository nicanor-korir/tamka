"use client";

import { AudioSourceLabel, Banner, SpeakerButton, WordCard } from "@tamka/ui";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { TrustInfo } from "@/components/trust/TrustInfo";
import { getJson } from "@/lib/api/client";
import { langTagFor } from "@/lib/languages";
import { apiPath, cardTags, pageHref, wordCount, type LexiconEntry, type LexiconPage, type LexiconQuery } from "@/lib/lexicon/types";
import { checkedByText } from "@/lib/trust/provenance";
import { badgeStatus } from "@/lib/trust/types";
import styles from "./lexicon.module.css";

/** One <audio> for the page; a second tap restarts the clip. */
function usePlayer(): (url: string) => void {
  const ref = useRef<HTMLAudioElement | null>(null);
  useEffect(() => {
    const audio = ref;
    return () => audio.current?.pause();
  }, []);
  return useCallback((url: string) => {
    try {
      const audio = (ref.current ??= new Audio());
      if (audio.src !== url) audio.src = url;
      audio.currentTime = 0;
      void audio.play()?.catch(() => undefined);
    } catch {
      // Autoplay policy or an unsupported clip.
    }
  }, []);
}

export interface LexiconResultsProps {
  query: LexiconQuery;
  initial: LexiconPage;
  /** Language code → name, for the card tags. */
  names: Record<string, string>;
  /** This render started from a ?cursor= page (no-JS Load more). */
  paged?: boolean;
}

/** The word card grid with Load more (`next_cursor`). Server-rendered first page; more pages append in place. */
export function LexiconResults({ query, initial, names, paged = false }: LexiconResultsProps) {
  const [items, setItems] = useState<LexiconEntry[]>(initial.items);
  const [cursor, setCursor] = useState<string | null>(initial.next_cursor);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const play = usePlayer();
  const gridRef = useRef<HTMLUListElement>(null);

  const loadMore = async () => {
    if (!cursor || loading) return;
    setLoading(true);
    setError(null);
    const before = items.length;
    try {
      const next = await getJson<LexiconPage>(apiPath(query, cursor));
      setItems((prev) => [...prev, ...next.items.filter((n) => !prev.some((p) => p.id === n.id))]);
      setCursor(next.next_cursor);
      // Move focus to the first new card's speaker or badge, so keyboard users carry on from there.
      requestAnimationFrame(() => gridRef.current?.children[before]?.querySelector<HTMLElement>("button")?.focus());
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

  return (
    <section aria-label="Words" className={styles.results}>
      <p className={styles.count} role="status">
        {summary}
      </p>
      {count === 0 && query.q ? <p className={styles.empty}>Try the English meaning, or fewer letters. Accents and tildes don&apos;t matter.</p> : null}
      <ul ref={gridRef} className={styles.grid}>
        {items.map((entry) => {
          const tag = langTagFor(entry.lang);
          const url = entry.audio_url;
          const trust = badgeStatus(entry.trust);
          const checked = trust === "verified" ? checkedByText(entry.checked_by) : null;
          return (
            <li key={entry.id} className={styles.cell}>
              <WordCard
                term={entry.text}
                lang={tag}
                gloss={entry.gloss_en}
                tags={cardTags(entry, names[entry.lang] ?? entry.lang)}
                trust={trust}
                audio={
                  url ? (
                    <span className={styles.audio}>
                      {entry.audio_source === "synthetic" ? <AudioSourceLabel source="synthetic" /> : null}
                      <SpeakerButton text={entry.text} source={entry.audio_source} onClick={() => play(url)} />
                    </span>
                  ) : null
                }
                badge={
                  <TrustInfo
                    status={trust}
                    origin={entry.origin}
                    checkedBy={entry.checked_by}
                    noReportNote="Something wrong with this word? Use “Report a problem” on a lesson that uses it, and a reviewer will check."
                  />
                }
                details={
                  checked || entry.pos ? (
                    <div className={styles.details}>
                      {checked ? <p className={styles.checked}>{checked}</p> : null}
                      {entry.pos ? (
                        <details className={styles.pos}>
                          <summary>
                            Details<span className="visually-hidden"> for {entry.text}</span>
                          </summary>
                          <dl>
                            <dt>Part of speech</dt>
                            <dd>{entry.pos}</dd>
                          </dl>
                        </details>
                      ) : null}
                    </div>
                  ) : undefined
                }
              />
            </li>
          );
        })}
      </ul>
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
