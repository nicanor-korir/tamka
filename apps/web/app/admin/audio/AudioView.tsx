import Link from "next/link";
import { clipLabel, day, type AudioPage } from "@/lib/admin/api";
import styles from "../admin.module.css";
import { StudioImportPanel } from "./StudioImportPanel";
import { TranscodePanel } from "./TranscodePanel";

/**
 * /admin/audio (A-01): every clip by source and listen status, and the recordings still stored as
 * the browser made them (before P2), with the transcode button.
 */
export function AudioView({ audio, languages }: { audio: AudioPage; languages: Array<{ code: string; name: string }> }) {
  const names = Object.fromEntries(languages.map((l) => [l.code, l.name]));
  return (
    <>
      <div className={styles.head}>
        <h1 className={styles.title}>Audio</h1>
        <p className={styles.lead}>
          Learners hear native recordings first, then a synthetic voice a reviewer approved. Every clip is stored as Ogg Opus 24 kbps; recordings made before
          that are converted here.
        </p>
      </div>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="clips-title">
        <div className={styles.panelHead}>
          <h2 id="clips-title" className={styles.h2}>
            Clips
          </h2>
          <p className={styles.caption}>
            {audio.opus} of {audio.total} stored as Opus.{" "}
            <Link className="tk-link" href="/reviewer/audio">
              Needs audio queue
            </Link>
          </p>
        </div>
        {audio.by_source.length === 0 ? (
          <p className={styles.muted}>No clips yet.</p>
        ) : (
          <div className={styles.scroll} role="region" aria-labelledby="clips-caption" tabIndex={0}>
            <table className={styles.table}>
              <caption id="clips-caption">Clips by source</caption>
              <thead>
                <tr>
                  <th scope="col">Source</th>
                  <th scope="col" className={styles.num}>
                    Clips
                  </th>
                </tr>
              </thead>
              <tbody>
                {audio.by_source.map((c) => (
                  <tr key={`${c.source}:${c.listen_status ?? ""}`}>
                    <th scope="row">{clipLabel(c)}</th>
                    <td className={`${styles.num} tk-mono`}>{c.clips}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {audio.studio ? <StudioImportPanel info={audio.studio} /> : null}

      <section className={`tk-card ${styles.panel}`} aria-labelledby="old-title">
        <div className={styles.panelHead}>
          <h2 id="old-title" className={styles.h2}>
            Not Opus yet <span className="tk-mono">({audio.not_opus})</span>
          </h2>
          <p className={styles.caption}>
            Each run converts a few clips, oldest first, and is safe to repeat: a converted clip isn&apos;t picked again.
          </p>
        </div>
        {audio.not_opus === 0 ? (
          <p className={styles.muted}>Every clip is Opus already.</p>
        ) : (
          <>
            <div className={styles.scroll} role="region" aria-labelledby="old-caption" tabIndex={0}>
              <table className={styles.table}>
                <caption id="old-caption">
                  {audio.not_opus > audio.old_clips.length ? `The oldest ${audio.old_clips.length} of ${audio.not_opus}` : "Recordings stored as the browser made them"}
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Recorded</th>
                    <th scope="col">Language</th>
                    <th scope="col">Item or word</th>
                    <th scope="col">Format</th>
                    <th scope="col">Source</th>
                  </tr>
                </thead>
                <tbody>
                  {audio.old_clips.map((c) => (
                    <tr key={c.id}>
                      <th scope="row">{day(c.created_at)}</th>
                      <td>{c.lang ? (names[c.lang] ?? c.lang) : <span className={styles.muted}>Unknown</span>}</td>
                      <td className={`${styles.wrap} tk-mono`}>{c.target_id}</td>
                      <td className="tk-mono">{c.format}</td>
                      <td>{c.source === "native" ? "Native" : "Synthetic"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
        <TranscodePanel remaining={audio.not_opus} max={audio.transcode_max} />
      </section>
    </>
  );
}
