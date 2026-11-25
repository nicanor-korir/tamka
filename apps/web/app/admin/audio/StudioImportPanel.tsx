"use client";

import { Banner, Button, type BannerTone } from "@tamka/ui";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { importStudioClips, studioClipLine, studioSummary, type StudioClip, type StudioImportInfo } from "@/lib/admin/api";
import { ConsentDialog } from "../../reviewer/voice/ConsentDialog";
import styles from "../admin.module.css";

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

/**
 * "Import studio recordings" (R-11): upload the zip `export-clips` wrote on your Mac. Each word take
 * becomes a native clip recorded by you, credited with your voice consent's name. Without a consent
 * that credits you, the panel asks for it first (the reviewer desk's consent form).
 */
export function StudioImportPanel({ info }: { info: StudioImportInfo }) {
  const id = useId();
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [replace, setReplace] = useState(false);
  const [busy, setBusy] = useState(false);
  const [consenting, setConsenting] = useState(false);
  const [notice, setNotice] = useState<{ tone: BannerTone; text: string } | null>(null);
  const [results, setResults] = useState<StudioClip[]>([]);
  const ready = info.consent && info.credit_name !== null;

  const go = async () => {
    if (!file || busy) return;
    if (file.size > info.max_mb * 1024 * 1024) {
      setNotice({ tone: "error", text: `That file is over ${info.max_mb} MB.` });
      return;
    }
    setBusy(true);
    setNotice(null);
    setResults([]);
    try {
      const out = await importStudioClips(file, replace);
      setResults(out.results);
      setNotice({ tone: out.skipped ? "warn" : "success", text: studioSummary(out) });
      router.refresh();
    } catch (e) {
      setNotice({ tone: "error", text: failure(e) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className={`tk-card ${styles.panel}`} aria-labelledby={`${id}-title`} data-studio-import={ready ? "ready" : "consent"}>
      <div className={styles.panelHead}>
        <h2 id={`${id}-title`} className={styles.h2}>
          Import studio recordings
        </h2>
        <p className={styles.caption}>
          Word takes from the voice studio become native clips of their words, recorded by you. On your Mac, run{" "}
          <code className="tk-mono">uv run python -m tamka_voices.studio export-clips --speaker &lt;you&gt; --lang &lt;code&gt;</code> in{" "}
          <code className="tk-mono">research/voices</code>, then upload the zip it writes. {info.imported} studio{" "}
          {info.imported === 1 ? "clip" : "clips"} in Tamka.
        </p>
      </div>
      {ready ? (
        <div className={styles.stack}>
          <p className={styles.muted}>Learners will see the clips credited to {info.credit_name}. They play only for verified words.</p>
          <div className={styles.form}>
            <div className={styles.field}>
              <label htmlFor={`${id}-zip`}>Studio zip (up to {info.max_mb} MB)</label>
              <input
                id={`${id}-zip`}
                type="file"
                accept=".zip,application/zip"
                className="tk-input"
                disabled={busy}
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
            </div>
            <div className={styles.field}>
              <label htmlFor={`${id}-replace`}>
                <input id={`${id}-replace`} type="checkbox" checked={replace} disabled={busy} onChange={(e) => setReplace(e.target.checked)} /> Replace
                existing native clips
              </label>
            </div>
            <Button variant="primary" disabled={busy || !file} aria-busy={busy || undefined} onClick={() => void go()}>
              {busy ? "Importing… (this can take a minute)" : "Import"}
            </Button>
          </div>
          <p className={styles.caption}>
            By default a word that already has a reviewer&apos;s recording is skipped. Importing the same zip again changes nothing; a newer take
            replaces your earlier import.
          </p>
        </div>
      ) : (
        <div className={styles.stack}>
          <p>
            {info.consent
              ? "Your voice consent doesn't credit you. Give it again with “Credit me by name” ticked, so learners see your name."
              : "Give your voice consent first, with “Credit me by name” ticked, so learners see your name."}
          </p>
          <div>
            <Button variant="primary" onClick={() => setConsenting(true)}>
              Give voice consent
            </Button>
          </div>
        </div>
      )}
      <div aria-live="polite">{notice ? <Banner tone={notice.tone}>{notice.text}</Banner> : null}</div>
      {results.length ? (
        <ul className={styles.results} aria-label="What happened to each clip">
          {results.map((r, n) => (
            <li key={`${r.line_id}-${n}`}>{studioClipLine(r)}</li>
          ))}
        </ul>
      ) : null}
      {consenting ? (
        <ConsentDialog
          languageName="Tamka"
          dialects={[]}
          onClose={() => setConsenting(false)}
          onConsented={() => {
            setConsenting(false);
            router.refresh();
          }}
        />
      ) : null}
    </section>
  );
}
