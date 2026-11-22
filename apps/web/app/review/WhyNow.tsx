"use client";

import { Banner } from "@tamka/ui";
import { useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { getMemory } from "@/lib/review/api";
import type { LexemeMemory, WordMemory } from "@/lib/review/types";
import { MemoryChart } from "./MemoryChart";
import styles from "./review.module.css";

export interface WhyNowProps {
  words: WordMemory[];
  /** The chart the server already fetched (the weakest due word). */
  initial: LexemeMemory | null;
  /** ISO time of the server render. */
  now: string;
  timeZone?: string;
  lang?: string;
}

/** "Why now?": the memory chart for one word, with a picker to look at any other word. */
export function WhyNow({ words, initial, now, timeZone, lang }: WhyNowProps) {
  const [selected, setSelected] = useState(initial?.lexeme.id ?? words[0]?.lexeme.id ?? "");
  const cache = useRef(new Map<string, LexemeMemory>(initial ? [[initial.lexeme.id, initial]] : []));
  const [memory, setMemory] = useState<LexemeMemory | null>(initial);
  const [status, setStatus] = useState<"idle" | "loading" | "error">("idle");
  const latest = useRef(selected);

  const choose = (id: string) => {
    setSelected(id);
    latest.current = id;
    const hit = cache.current.get(id);
    if (hit) {
      setMemory(hit);
      setStatus("idle");
      return;
    }
    setStatus("loading");
    getMemory(id)
      .then((m) => {
        cache.current.set(id, m);
        if (latest.current !== id) return;
        setMemory(m);
        setStatus("idle");
      })
      .catch((e: unknown) => {
        if (latest.current !== id) return;
        setStatus(e instanceof ApiError && e.status === 404 ? "idle" : "error");
        setMemory(null);
      });
  };

  const word = words.find((w) => w.lexeme.id === selected)?.lexeme ?? memory?.lexeme;

  return (
    <section className={`tk-card ${styles.panel}`} aria-labelledby="why-title">
      <h2 id="why-title" className={styles.panelTitle}>
        Why now?{" "}
        {word ? (
          <>
            Your memory of “<span lang={lang}>{word.text}</span>”
          </>
        ) : null}
      </h2>

      {words.length > 1 ? (
        <div className={styles.picker}>
          <label htmlFor="why-word">Show another word</label>
          <select id="why-word" className="tk-input" value={selected} onChange={(e) => choose(e.target.value)}>
            {words.map((w) => (
              <option key={w.lexeme.id} value={w.lexeme.id} lang={lang}>
                {w.lexeme.text} ({w.lexeme.gloss_en})
              </option>
            ))}
          </select>
        </div>
      ) : null}

      <p className="visually-hidden" aria-live="polite">
        {status === "loading" ? "Loading the chart…" : ""}
      </p>
      {status === "error" ? <Banner tone="error">We couldn&apos;t load this chart. Try another word or reload.</Banner> : null}
      {memory && memory.lexeme.id === selected ? (
        <MemoryChart memory={memory} now={new Date(now)} timeZone={timeZone} lang={lang} />
      ) : status === "loading" ? (
        <p className={styles.muted}>Loading the chart…</p>
      ) : status === "idle" ? (
        <p className={styles.muted}>Practise this word once and its memory curve shows up here.</p>
      ) : null}

      <p className={styles.explain}>
        Each review makes the word last longer, so gaps grow from days to weeks. Tamka&apos;s memory model learns how quickly <i>you</i> forget, per word.
      </p>
    </section>
  );
}
