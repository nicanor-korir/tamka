import { Banner } from "@tamka/ui";
import type { Metadata } from "next";
import { apiGet } from "@/lib/api-server";
import type { FullRun, Quality } from "@/lib/quality/types";
import { QualityView } from "./QualityView";
import styles from "./quality.module.css";

export const metadata: Metadata = {
  title: "Model quality · Tamka",
  description: "How well each model translates Kenyan languages, measured on frozen test sets.",
};

/** /quality (M6-03): public, server-rendered from GET /v1/quality (+ the latest run's config). */
export default async function QualityPage() {
  const quality = await apiGet<Quality>("/v1/quality", { revalidate: 60 });
  if (!quality.ok) {
    return (
      <main id="main" className={styles.main}>
        <h1 className={styles.title}>Model quality</h1>
        <Banner tone="error">The quality service isn&apos;t answering right now. Try again in a moment.</Banner>
      </main>
    );
  }
  const runId = quality.data.latest.run?.id;
  const run = runId ? await apiGet<FullRun>(`/v1/evals/runs/${encodeURIComponent(runId)}`, { revalidate: 3600 }) : null;
  return <QualityView quality={quality.data} run={run?.ok ? run.data : null} />;
}
