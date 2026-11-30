import { Banner } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Logo } from "@/components/Logo";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import type { Queue } from "@/lib/trust/types";
import styles from "../reviewer.module.css";
import { SuggestWordForm } from "./SuggestWordForm";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Suggest a word");

const LOGIN = "/save?intent=login";

/**
 * /reviewer/suggest (M7-07; design: Suggest a word). Reviewers only, for their languages: the
 * queue call tells us the role (403 forbidden_role) and the languages with their dialects.
 */
export default async function SuggestPage({ searchParams }: { searchParams: Promise<{ lang?: string | string[] }> }) {
  const params = await searchParams;
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const queue = await apiGet<Queue>("/v1/reviewer/queue?limit=1", { session: true });
  if (!queue.ok) {
    if (queue.status === 401) redirect(LOGIN);
    const text =
      queue.status === 403
        ? "Suggesting words needs a reviewer account. If you've been invited to review, log in with that email."
        : "The review service isn't answering right now. Try again in a moment.";
    return (
      <main id="main" className={styles.gate}>
        <h1 className={styles.gateTitle}>We couldn&apos;t open Suggest a word</h1>
        <Banner tone="error">{text}</Banner>
        <Link className="tk-btn tk-btn-primary" href={queue.status === 403 ? LOGIN : "/reviewer/suggest"}>
          {queue.status === 403 ? "Log in" : "Try again"}
        </Link>
      </main>
    );
  }
  const lang = typeof params.lang === "string" ? params.lang : undefined;

  return (
    <div className={styles.page}>
      <header className={styles.top}>
        <div className={`${styles.container} ${styles.topInner}`}>
          <Logo size="sm" href="/learn" />
          <span className={styles.role}>Reviewer</span>
          <Link className="tk-link" href="/reviewer">
            Back to the review queue
          </Link>
        </div>
      </header>
      <main id="main" className={styles.container}>
        <div className={styles.suggestHead}>
          <h1 className={styles.suggestTitle}>Suggest a word</h1>
          <p>Heard something we&apos;re missing? Another reviewer checks every suggestion before it reaches the lexicon or a lesson.</p>
        </div>
        <SuggestWordForm languages={queue.data.languages} leads={queue.data.leads} initialLang={lang} />
      </main>
    </div>
  );
}
