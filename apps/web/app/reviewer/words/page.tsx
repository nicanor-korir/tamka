import { Banner } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import type { Queue } from "@/lib/trust/types";
import { wordQueryFrom, wordQueueParams, wordReviewHref } from "@/lib/trust/words";
import styles from "../reviewer.module.css";
import { WordReview } from "./WordReview";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Word review");

const LOGIN = "/save?intent=login";

type Params = Record<string, string | string[] | undefined>;

/**
 * /reviewer/words (R-10): review words fast, one language at a time, by topic and source, one
 * keypress per word (docs/07 → Reviewing words). `?lang=` (default: a language you lead, else your
 * first), `?topic=` (`none` = no topic), `?source=`, `?sort=oldest` (default: topic, then A to Z).
 * The first page is server-rendered; deciding and paging happen in the browser.
 */
export default async function WordReviewRoute({ searchParams }: { searchParams: Promise<Params> }) {
  const params = await searchParams;
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const lang = typeof params.lang === "string" ? params.lang : "";
  if (!lang) {
    // One language at a time: pick a default (a language you lead, else your first) and say so in the URL.
    const me = await apiGet<Queue>("/v1/reviewer/queue?limit=1", { session: true });
    if (!me.ok) return failed(me.status, me.code);
    const codes = Object.keys(me.data.languages);
    const pick = (me.data.leads ?? []).find((l) => codes.includes(l)) ?? codes[0];
    if (pick) redirect(wordReviewHref({ ...wordQueryFrom(params, pick) }));
    return failed(403, "language_not_assigned");
  }
  const query = wordQueryFrom(params, lang);
  const page = await apiGet<Queue>(`/v1/reviewer/queue?${wordQueueParams(query).toString()}`, { session: true });
  if (!page.ok) return failed(page.status, page.code);
  return <WordReview initial={page.data} query={query} />;
}

function failed(status: number, code?: string) {
  if (status === 401) redirect(LOGIN);
  const notReviewer = status === 403 && code === "forbidden_role";
  const text = notReviewer
    ? "Word review needs a reviewer account. If you've been invited to review, log in with that email."
    : status === 403
      ? "You don't review that language. Pick one of yours."
      : "The review service isn't answering right now. Nothing you decided is lost.";
  return (
    <main id="main" className={styles.gate}>
      <h1 className={styles.gateTitle}>We couldn&apos;t open word review</h1>
      <Banner tone="error">{text}</Banner>
      <Link className="tk-btn tk-btn-primary" href={notReviewer ? LOGIN : "/reviewer"}>
        {notReviewer ? "Log in" : "Open the review queue"}
      </Link>
    </main>
  );
}
