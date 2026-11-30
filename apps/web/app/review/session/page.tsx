import { Banner } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { LessonPlayer } from "@/app/lesson/[id]/LessonPlayer";
import styles from "@/app/lesson/[id]/lesson.module.css";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { pickLanguage } from "@/lib/learn/path";
import type { Me } from "@/lib/learn/types";
import { parseMode, reviewHref, sessionHref } from "@/lib/review/api";
import type { ReviewSessionPayload } from "@/lib/review/types";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Review");

/**
 * /review/session?lang=&mode= (M4-02). Due cards as items from GET /reviews/session, played by the
 * lesson player (no fork). Same language rule as /learn: no session or no enrolment → /start.
 */
export default async function ReviewSessionPage({ searchParams }: { searchParams: Promise<{ lang?: string | string[]; mode?: string | string[] }> }) {
  const params = await searchParams;
  if (!(await hasSessionCookie())) redirect("/start");

  const me = await apiGet<Me>("/v1/me", { session: true });
  if (!me.ok && me.status === 401) redirect("/start");
  const lang = me.ok ? pickLanguage(me.data.enrolments, typeof params.lang === "string" ? params.lang : null, me.data.settings.main_lang) : null;
  if (me.ok && !lang) redirect("/start");
  const mode = parseMode(params.mode);

  const res = lang ? await apiGet<ReviewSessionPayload>(`/v1/reviews/session?lang=${encodeURIComponent(lang)}&mode=${mode}`, { session: true }) : null;
  if (!lang || !res?.ok) {
    return (
      <main id="main" className={styles.shell}>
        <div className={styles.body}>
          <h1 className={styles.prompt}>We couldn&apos;t load your review</h1>
          <Banner tone="error">The review service isn&apos;t answering right now. Your progress is safe.</Banner>
          <Link className="tk-btn tk-btn-primary tk-btn-block" href={lang ? sessionHref(lang, mode) : "/review"}>
            Try again
          </Link>
          {lang ? (
            <Link className="tk-btn tk-btn-block" href={reviewHref(lang)}>
              Back to reviews
            </Link>
          ) : null}
        </div>
      </main>
    );
  }

  // Keyed by the session token so a new visit starts a fresh run.
  return <LessonPlayer key={res.data.review_session_id} source={{ kind: "review", lang, mode, payload: res.data }} />;
}
