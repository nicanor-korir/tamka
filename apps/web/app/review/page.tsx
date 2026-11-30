import { Banner } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { pickLanguage } from "@/lib/learn/path";
import type { Me } from "@/lib/learn/types";
import { parseMode } from "@/lib/review/api";
import { defaultWord } from "@/lib/review/summary";
import type { LexemeMemory, ReviewSummary } from "@/lib/review/types";
import type { Notification } from "@/lib/trust/types";
import { ReviewHub } from "./ReviewHub";
import styles from "./review.module.css";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Review");

/**
 * /review (M4-03). Same language rule as /learn: `?lang=` if enrolled, else the newest enrolment;
 * no session or no enrolment → onboarding. `?mode=listening` preselects the Listening review
 * (the weakest-skill tip on /progress links here).
 */
export default async function ReviewPage({ searchParams }: { searchParams: Promise<{ lang?: string | string[]; mode?: string | string[] }> }) {
  const { lang: requested, mode } = await searchParams;
  if (!(await hasSessionCookie())) redirect("/start");

  const me = await apiGet<Me>("/v1/me", { session: true });
  if (!me.ok && me.status === 401) redirect("/start");
  if (!me.ok) return <LoadError />;

  const lang = pickLanguage(me.data.enrolments, typeof requested === "string" ? requested : null, me.data.settings.main_lang);
  if (!lang) redirect("/start");

  const [summary, notes] = await Promise.all([
    apiGet<ReviewSummary>(`/v1/reviews/summary?lang=${encodeURIComponent(lang)}`, { session: true }),
    apiGet<{ notifications: Notification[] }>("/v1/notifications", { session: true }),
  ]);
  if (!summary.ok) return <LoadError />;

  const now = new Date();
  const word = defaultWord(summary.data, now);
  const memory = word ? await apiGet<LexemeMemory>(`/v1/lexemes/${encodeURIComponent(word.lexeme.id)}/memory`, { session: true }) : null;

  return (
    <ReviewHub
      lang={lang}
      summary={summary.data}
      memory={memory?.ok ? memory.data : null}
      now={now.toISOString()}
      timeZone={me.data.timezone || undefined}
      notifications={notes.ok ? notes.data.notifications : []}
      mode={parseMode(mode)}
    />
  );
}

function LoadError() {
  return (
    <main id="main" className={styles.error}>
      <h1 className={styles.heroTitle}>We couldn&apos;t load your reviews</h1>
      <Banner tone="error">The review service isn&apos;t answering right now. Your progress is safe.</Banner>
      <Link className="tk-btn tk-btn-primary" href="/review">
        Try again
      </Link>
    </main>
  );
}
