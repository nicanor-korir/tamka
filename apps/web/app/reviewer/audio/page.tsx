import { Banner } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import type { NeedsAudioPage, Queue } from "@/lib/trust/types";
import styles from "../reviewer.module.css";
import { NeedsAudioDesk } from "./NeedsAudioDesk";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Needs audio");

const LOGIN = "/save?intent=login";

/**
 * /reviewer/audio (P2): verified words and lesson items in the reviewer's languages that have no
 * native audio yet, Nandi first, with per-language counts. Reviewers record them here, and listen
 * to synthetic drafts (Nandi) before learners hear them. `?lang=` narrows to one language.
 */
export default async function NeedsAudioRoute({ searchParams }: { searchParams: Promise<{ lang?: string | string[] }> }) {
  const params = await searchParams;
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const lang = typeof params.lang === "string" ? params.lang : "";
  const q = new URLSearchParams({ limit: "500" });
  if (lang) q.set("lang", lang);
  const [queue, needs] = await Promise.all([
    apiGet<Queue>("/v1/reviewer/queue?limit=1", { session: true }),
    apiGet<NeedsAudioPage>(`/v1/reviewer/needs-audio?${q.toString()}`, { session: true }),
  ]);
  if (!queue.ok || !needs.ok) {
    const failed = !queue.ok ? queue : needs.ok ? null : needs;
    if (failed?.status === 401) redirect(LOGIN);
    const text =
      failed?.status === 403 && failed.code === "forbidden_role"
        ? "Recording needs a reviewer account. If you've been invited to review, log in with that email."
        : failed?.status === 403
          ? "You don't review that language. Pick one of yours."
          : "The review service isn't answering right now. Try again in a moment.";
    return (
      <main id="main" className={styles.gate}>
        <h1 className={styles.gateTitle}>We couldn&apos;t open Needs audio</h1>
        <Banner tone="error">{text}</Banner>
        <Link className="tk-btn tk-btn-primary" href={failed?.status === 403 && failed.code === "forbidden_role" ? LOGIN : "/reviewer/audio"}>
          {failed?.status === 403 && failed.code === "forbidden_role" ? "Log in" : "Try again"}
        </Link>
      </main>
    );
  }
  return <NeedsAudioDesk initial={needs.data} languages={queue.data.languages} lang={lang} />;
}
