"use client";

import { Banner, Button, type BannerTone } from "@tamka/ui";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ApiError } from "@/lib/api/client";
import { transcodeClips, transcodeLine, transcodeSummary, type TranscodeResult } from "@/lib/admin/api";
import styles from "../admin.module.css";

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

/**
 * Transcode old browser recordings to Opus (A-01), a few per click: the same code as
 * `python -m tamka.admin transcode-clips`. "Check first" is a dry run that changes nothing.
 */
export function TranscodePanel({ remaining, max }: { remaining: number; max: number }) {
  const router = useRouter();
  const [limit, setLimit] = useState(Math.min(5, max));
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: BannerTone; text: string } | null>(null);
  const [results, setResults] = useState<TranscodeResult[]>([]);
  const sizes = [1, 5, 10, 20].filter((n) => n <= max);

  const go = async (dryRun: boolean) => {
    setBusy(true);
    setNotice(null);
    try {
      const out = await transcodeClips(limit, dryRun);
      setResults(out.results);
      const skipped = out.results.some((r) => r.outcome === "skipped");
      setNotice({ tone: skipped ? "warn" : out.results.length ? "success" : "info", text: transcodeSummary(out, dryRun) });
      if (!dryRun) router.refresh();
    } catch (e) {
      setNotice({ tone: "error", text: failure(e) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={styles.stack}>
      <div className={styles.form}>
        <div className={styles.field}>
          <label htmlFor="transcode-limit">Clips per run</label>
          <select id="transcode-limit" className={`tk-input ${styles.select}`} value={limit} disabled={busy} onChange={(e) => setLimit(Number(e.target.value))}>
            {sizes.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </div>
        <Button disabled={busy || remaining === 0} onClick={() => void go(true)}>
          Check first (dry run)
        </Button>
        <Button variant="primary" disabled={busy || remaining === 0} aria-busy={busy || undefined} onClick={() => void go(false)}>
          {busy ? "Working…" : "Transcode to Opus"}
        </Button>
      </div>
      <div aria-live="polite">{notice ? <Banner tone={notice.tone}>{notice.text}</Banner> : null}</div>
      {results.length ? (
        <ul className={styles.results} aria-label="What happened to each clip">
          {results.map((r) => (
            <li key={r.id}>{transcodeLine(r)}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
