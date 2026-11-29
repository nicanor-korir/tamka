"use client";

import { Banner } from "@tamka/ui";
import { useCallback, useEffect, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { getListenPage, sendAnswer, type ListenPage, type Pick } from "@/lib/listening/api";
import styles from "../listen.module.css";

const CHOICES: Array<{ value: Pick; label: string }> = [
  { value: "A", label: "A" },
  { value: "B", label: "B" },
  { value: "unsure", label: "Not sure" },
];

type Load = { state: "loading" } | { state: "gone" } | { state: "error" } | { state: "ready"; page: ListenPage };

/**
 * The listener's blind test (R-13): per pair, clip A and clip B (one is a real person, one a
 * synthetic voice; the page doesn't know which) and "Which one is a real person speaking?". Each
 * answer is saved on change; nothing says whether it was right. Clip links last 15 minutes, so a
 * clip that fails to load fetches fresh links.
 */
export function ListenTest({ token }: { token: string }) {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [picks, setPicks] = useState<Record<string, Pick>>({});
  const [status, setStatus] = useState<string>("");

  const fetchPage = useCallback(
    () =>
      getListenPage(token).then(
        (page) => {
          setLoad({ state: "ready", page });
          setPicks((old) => ({ ...Object.fromEntries(page.pairs.filter((p) => p.picked).map((p) => [p.id, p.picked as Pick])), ...old }));
        },
        (e: unknown) => setLoad(e instanceof ApiError && e.status === 404 ? { state: "gone" } : { state: "error" }),
      ),
    [token],
  );

  useEffect(() => {
    void fetchPage();
  }, [fetchPage]);

  // A clip link expired (15 minutes): fetch fresh links, at most once a minute.
  const [lastRefresh, setLastRefresh] = useState(0);
  const refresh = () => {
    const now = Date.now();
    if (now - lastRefresh < 60_000) return;
    setLastRefresh(now);
    void fetchPage();
  };

  if (load.state === "loading") return <p className={styles.muted}>Loading the test…</p>;
  if (load.state === "gone")
    return (
      <>
        <h1 className={styles.title}>This link doesn&apos;t work</h1>
        <p className={styles.lead}>It has expired, was withdrawn, or the test has ended. Ask the person who sent it for a new one.</p>
      </>
    );
  if (load.state === "error")
    return (
      <>
        <h1 className={styles.title}>We couldn&apos;t load the test</h1>
        <Banner tone="error">Check your connection and reload the page.</Banner>
      </>
    );

  const { page } = load;
  const answered = page.pairs.filter((p) => picks[p.id]).length;

  const choose = async (pairId: string, n: number, picked: Pick) => {
    setPicks((old) => ({ ...old, [pairId]: picked }));
    setStatus(`Saving pair ${n}…`);
    try {
      await sendAnswer(token, pairId, picked);
      setStatus(`Saved pair ${n}.`);
    } catch (e) {
      setStatus(e instanceof ApiError && e.status === 404 ? "This link has stopped working, so the answer wasn't saved." : `Pair ${n} wasn't saved. Try again.`);
    }
  };

  return (
    <>
      <h1 className={styles.title}>{page.title}</h1>
      <p className={styles.lead}>
        Each pair has two recordings of the same words. One is a real person; the other is a computer voice. Listen to both, then choose the one you think is
        a real person speaking. If you can&apos;t tell, choose “Not sure”. There are no right answers to look up: your ears are what we want to learn from.
      </p>
      <p className={styles.progress}>
        {answered} of {page.total} pairs answered
      </p>
      <p className={styles.saved} role="status" aria-live="polite">
        {status}
      </p>

      {page.pairs.map((pair, i) => {
        const n = i + 1;
        const name = `pair-${pair.id}`;
        return (
          <section key={pair.id} className={`tk-card ${styles.pair}`} aria-labelledby={`${name}-legend`}>
            <fieldset className={styles.fieldset}>
              <legend id={`${name}-legend`} className={styles.legend}>
                Pair {n} of {page.total}
              </legend>
              <p className={styles.text} lang={page.lang === "kln-nandi" ? "niq" : page.lang}>
                {pair.text}
              </p>
              <div className={styles.clips}>
                {(["A", "B"] as const).map((side) => (
                  <div key={side} className={styles.clip}>
                    <span id={`${name}-${side}`}>Recording {side}</span>
                    <audio
                      controls
                      preload="none"
                      aria-labelledby={`${name}-${side}`}
                      src={side === "A" ? pair.a_url : pair.b_url}
                      onError={refresh}
                    />
                  </div>
                ))}
              </div>
              <p className={styles.question} id={`${name}-q`}>
                Which one is a real person speaking?
              </p>
              <div className={styles.choices} role="radiogroup" aria-labelledby={`${name}-q`}>
                {CHOICES.map((c) => (
                  <label key={c.value} className={styles.choice}>
                    <input
                      type="radio"
                      name={name}
                      value={c.value}
                      checked={picks[pair.id] === c.value}
                      onChange={() => void choose(pair.id, n, c.value)}
                    />
                    {c.label}
                  </label>
                ))}
              </div>
            </fieldset>
          </section>
        );
      })}

      <p className={styles.muted}>
        Your answers are saved as you go, and you can change them until the link expires. Tamka keeps only your answers, not your name, email or voice.
      </p>
    </>
  );
}
