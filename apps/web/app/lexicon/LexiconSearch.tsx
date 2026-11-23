"use client";

import { Icon, Switch } from "@tamka/ui";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { pageHref, type LexiconQuery } from "@/lib/lexicon/types";
import styles from "./lexicon.module.css";

export const SEARCH_DEBOUNCE_MS = 300;

/**
 * The search form. Without JS it is a plain GET form (`/lexicon?q=&lang=&verified=`); with JS the
 * results follow the typing (debounced) and the switch applies at once, via router.replace. The
 * "Verified only" switch is for development builds only (the page decides, as /styleguide does).
 */
export function LexiconSearch({ query, showVerifiedToggle = true }: { query: LexiconQuery; showVerifiedToggle?: boolean }) {
  const router = useRouter();
  const [q, setQ] = useState(query.q);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  const go = (next: LexiconQuery) => {
    if (timer.current) clearTimeout(timer.current);
    router.replace(pageHref(next), { scroll: false });
  };

  return (
    <form
      className={styles.search}
      action="/lexicon"
      method="get"
      role="search"
      onSubmit={(e) => {
        e.preventDefault();
        go({ ...query, q: q.trim() });
      }}
    >
      <div className={styles.searchRow}>
        <label htmlFor="lexicon-q" className="visually-hidden">
          Search the lexicon
        </label>
        <span className={styles.searchIcon} aria-hidden="true">
          <Icon name="search" />
        </span>
        <input
          id="lexicon-q"
          className={`tk-input ${styles.searchInput}`}
          type="search"
          name="q"
          value={q}
          maxLength={200}
          autoComplete="off"
          placeholder="Search in any language or in English"
          onChange={(e) => {
            const value = e.target.value;
            setQ(value);
            if (timer.current) clearTimeout(timer.current);
            timer.current = setTimeout(() => go({ ...query, q: value.trim() }), SEARCH_DEBOUNCE_MS);
          }}
        />
        <button type="submit" className="tk-btn">
          Search
        </button>
      </div>
      {query.lang ? <input type="hidden" name="lang" value={query.lang} /> : null}
      {showVerifiedToggle ? (
        <div className={styles.verified}>
          {/* Unchecked boxes send nothing: this hidden "false" comes first, a checked box's "true" wins. */}
          <input type="hidden" name="verified" value="false" />
          <Switch
            name="verified"
            value="true"
            label="Verified only"
            description="Words no native speaker has approved yet only show on development builds. Everyone else sees verified words."
            checked={query.verified}
            onChange={(e) => go({ ...query, q: q.trim(), verified: e.target.checked })}
          />
        </div>
      ) : null}
    </form>
  );
}
