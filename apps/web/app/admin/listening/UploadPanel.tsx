"use client";

import { Banner, Button, type BannerTone } from "@tamka/ui";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { uploadBundle } from "@/lib/listening/api";
import styles from "../admin.module.css";

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

/** Upload a listening-test bundle (`eval_voice --bundle`), R-13. */
export function UploadPanel({ maxMb, maxPairs }: { maxMb: number; maxPairs: number }) {
  const id = useId();
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: BannerTone; text: string } | null>(null);

  const go = async () => {
    if (!file || busy) return;
    if (file.size > maxMb * 1024 * 1024) {
      setNotice({ tone: "error", text: `That file is over ${maxMb} MB.` });
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const test = await uploadBundle(file);
      setNotice({ tone: "success", text: `Uploaded “${test.title}”: ${test.pairs} pairs. Open it to invite listeners.` });
      router.push(`/admin/listening/${test.id}`);
    } catch (e) {
      setNotice({ tone: "error", text: failure(e) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className={`tk-card ${styles.panel}`} aria-labelledby={`${id}-title`}>
      <div className={styles.panelHead}>
        <h2 id={`${id}-title`} className={styles.h2}>
          Upload a listening test
        </h2>
        <p className={styles.caption}>
          On the machine with the rendered clips, run{" "}
          <code className="tk-mono">uv run python -m tamka_voices.eval_voice --config &lt;config&gt; --speaker &lt;id&gt; --page-only --bundle</code> in{" "}
          <code className="tk-mono">research/voices</code>, then upload <code className="tk-mono">listen/listening-bundle.zip</code> (up to {maxPairs}{" "}
          pairs).
        </p>
      </div>
      <div className={styles.form}>
        <div className={styles.field}>
          <label htmlFor={`${id}-zip`}>Listening bundle (up to {maxMb} MB)</label>
          <input
            id={`${id}-zip`}
            type="file"
            accept=".zip,application/zip"
            className="tk-input"
            disabled={busy}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </div>
        <Button variant="primary" disabled={busy || !file} aria-busy={busy || undefined} onClick={() => void go()}>
          {busy ? "Uploading…" : "Upload"}
        </Button>
      </div>
      <div aria-live="polite">{notice ? <Banner tone={notice.tone}>{notice.text}</Banner> : null}</div>
    </section>
  );
}
