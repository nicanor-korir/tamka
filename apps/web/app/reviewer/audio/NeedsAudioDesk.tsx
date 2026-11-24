"use client";

import { Banner, Tag } from "@tamka/ui";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Logo } from "@/components/Logo";
import { ApiError } from "@/lib/api/client";
import { langTag, languageName } from "@/lib/lesson/language";
import type { NeedsAudioPage, NeedsAudioTarget, VoiceInfo } from "@/lib/trust/types";
import { getNeedsAudio, getTargetVoice, nativeShare } from "@/lib/voice/api";
import { ListenCheck, VoiceRecorder } from "../TaskCard";
import styles from "../reviewer.module.css";

export interface NeedsAudioDeskProps {
  initial: NeedsAudioPage;
  /** The reviewer's languages and their dialects (GET /reviewer/queue). */
  languages: Record<string, string[]>;
  /** "" = all the reviewer's languages. */
  lang: string;
}

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

/** The tags on a queue entry: what learners hear now and the synthetic draft's state. */
export function needsAudioTags(t: NeedsAudioTarget): string[] {
  const tags: string[] = [];
  if (t.listen === "pending") tags.push("Listen check");
  if (t.listen === "rejected") tags.push("Draft rejected");
  if (t.served === "synthetic") tags.push("Synthetic voice for now");
  if (t.covers > 0) tags.push(t.covers === 1 ? "Plays in 1 item" : `Plays in ${t.covers} items`);
  return tags;
}

const keyOf = (t: { kind: string; id: string }): string => `${t.kind}:${t.id}`;

/**
 * The "Needs audio" queue (P2, owner 2026-11-23): verified words and lesson items without native
 * audio, Nandi first. Pick one, record it (same consent, upload and delete as on a task card),
 * or listen to its synthetic draft. Counts per language at the top.
 */
export function NeedsAudioDesk({ initial, languages, lang: initialLang }: NeedsAudioDeskProps) {
  const [page, setPage] = useState(initial);
  const [lang, setLang] = useState(initialLang);
  const [selected, setSelected] = useState<NeedsAudioTarget | null>(initial.targets[0] ?? null);
  // The card's voice info, for the target and refresh it was loaded for (stale ones aren't shown).
  const [loaded, setLoaded] = useState<{ key: string; voice: VoiceInfo } | null>(null);
  const [epoch, setEpoch] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const codes = Object.keys(languages);
  const wanted = selected ? `${keyOf(selected)}#${epoch}` : null;
  const voice = loaded && loaded.key === wanted ? loaded.voice : null;

  useEffect(() => {
    if (!selected || !wanted) return;
    let live = true;
    getTargetVoice(selected.kind, selected.id)
      .then((v) => {
        if (live) setLoaded({ key: wanted, voice: v });
      })
      .catch((e: unknown) => {
        if (live) setError(failure(e));
      });
    return () => {
      live = false;
    };
  }, [selected, wanted]);

  /** Counts and the list again (after a recording, a deletion or a listen check). */
  const reload = async (forLang = lang) => {
    try {
      const next = await getNeedsAudio(forLang || undefined);
      setPage(next);
      return next;
    } catch (e) {
      setError(failure(e));
      return null;
    }
  };

  const pick = (t: NeedsAudioTarget) => {
    setError(null);
    setSelected(t);
    requestAnimationFrame(() => headingRef.current?.focus());
  };

  const switchLanguage = async (next: string) => {
    setLang(next);
    setBusy(true);
    const fresh = await reload(next);
    setSelected(fresh?.targets[0] ?? null);
    setBusy(false);
  };

  const dialects = selected ? (languages[selected.lang] ?? ["standard"]) : [];
  const left = page.total;

  return (
    <div className={styles.page}>
      <header className={styles.top}>
        <div className={`${styles.container} ${styles.topInner}`}>
          <Logo size="sm" href="/learn" />
          <h1 className="visually-hidden">Needs audio</h1>
          <span className={styles.role}>Reviewer</span>
          {codes.length > 1 ? (
            <div className={styles.langPick}>
              <label htmlFor="needs-audio-lang" className="visually-hidden">
                Language
              </label>
              <select id="needs-audio-lang" className={`tk-input ${styles.select}`} value={lang} disabled={busy} onChange={(e) => void switchLanguage(e.target.value)}>
                <option value="">All my languages</option>
                {codes.map((code) => (
                  <option key={code} value={code}>
                    {languageName(code)}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          <Link className="tk-link" href={lang ? `/reviewer?lang=${encodeURIComponent(lang)}` : "/reviewer"}>
            Back to the review queue
          </Link>
          <div className={styles.left}>
            <p aria-live="polite" data-needs-audio-count={left}>
              {left === 1 ? "1 needs audio" : `${left} need audio`}
            </p>
          </div>
        </div>
      </header>

      {/* A labelled section is a landmark, so the counts aren't loose page content (axe "region"). */}
      <section className={styles.container} aria-label="Audio progress">
        <ul className={styles.audioCounts} aria-label="Native audio so far">
          {page.languages.map((c) => (
            <li key={c.lang} data-lang={c.lang}>
              <span>{nativeShare(c)}</span>
              {c.drafts_to_check > 0 ? <Tag>{c.drafts_to_check === 1 ? "1 draft to listen to" : `${c.drafts_to_check} drafts to listen to`}</Tag> : null}
            </li>
          ))}
        </ul>
      </section>

      <div className={`${styles.container} ${styles.columns}`}>
        <nav className={styles.queue} aria-labelledby="needs-audio-title">
          <h2 id="needs-audio-title" className={styles.queueTitle}>
            Needs audio
          </h2>
          {page.targets.length === 0 ? (
            <p className={styles.muted}>Every verified word and lesson item here has native audio. Thank you!</p>
          ) : (
            <ol className={styles.queueList}>
              {page.targets.map((t) => {
                const current = selected !== null && keyOf(selected) === keyOf(t);
                return (
                  <li key={keyOf(t)}>
                    <button
                      type="button"
                      className={styles.queueItem}
                      aria-current={current ? "true" : undefined}
                      data-target-id={t.id}
                      data-target-kind={t.kind}
                      onClick={() => pick(t)}
                    >
                      <span className={styles.preview} lang={langTag(t.lang)}>
                        {t.text}
                      </span>
                      <span className={styles.queueMeta}>
                        {t.gloss_en ? `${t.gloss_en} · ` : ""}
                        {t.kind === "lexeme" ? "Word" : "Lesson item"}
                      </span>
                      <span className={styles.queueTags}>
                        {lang === "" ? <Tag>{languageName(t.lang)}</Tag> : null}
                        {needsAudioTags(t).map((tag) => (
                          <Tag key={tag}>{tag}</Tag>
                        ))}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ol>
          )}
        </nav>

        <main id="main" className={styles.main}>
          {error ? <Banner tone="error">{error}</Banner> : null}
          {selected ? (
            <article className={styles.task} aria-labelledby="needs-audio-target" data-needs-audio-target={selected.id}>
              <div className={styles.taskHead}>
                <h2 id="needs-audio-target" ref={headingRef} tabIndex={-1} className={styles.taskTitle}>
                  {selected.kind === "lexeme" ? `Record this ${languageName(selected.lang)} word` : `Record this ${languageName(selected.lang)} lesson item`}
                </h2>
              </div>
              <p className={styles.meta}>
                {selected.kind === "lexeme" ? "Word" : "Lesson item"} · <span className={styles.mono}>{selected.id}</span>
                {selected.gloss_en ? ` · means “${selected.gloss_en}”` : ""}
              </p>
              {voice?.served ? (
                <p className={styles.muted}>
                  Learners hear {voice.served.source === "native" ? "a native recording" : "an approved synthetic voice"} for now. A native recording replaces it.
                </p>
              ) : (
                <p className={styles.muted}>Learners hear nothing for this yet.</p>
              )}
              {voice === null ? (
                <p className={styles.muted}>Loading…</p>
              ) : (
                <>
                  <VoiceRecorder
                    key={`rec:${keyOf(selected)}:${epoch}`}
                    target={{ kind: selected.kind, id: selected.id }}
                    lang={selected.lang}
                    dialects={dialects}
                    voice={voice}
                    verified
                    onChange={() => void reload()}
                  />
                  {voice.listen ? (
                    <ListenCheck
                      key={`listen:${voice.listen.id}:${epoch}`}
                      clip={voice.listen}
                      text={voice.text}
                      lang={selected.lang}
                      onChange={() => {
                        void reload();
                        setEpoch((n) => n + 1);
                      }}
                    />
                  ) : null}
                </>
              )}
            </article>
          ) : (
            <p className={styles.empty}>Nothing needs audio here.</p>
          )}
          <p className={styles.footnote}>
            Native recordings always win. A word&apos;s recording also plays in lesson items that say exactly that word. Synthetic drafts are never
            played to learners until a reviewer of the language says they sound right.
          </p>
        </main>
      </div>
    </div>
  );
}
