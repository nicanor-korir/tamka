import { Banner } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { pickLanguage } from "@/lib/learn/path";
import type { CoursePath, Me, PhraseOfTheDay } from "@/lib/learn/types";
import type { Notification } from "@/lib/trust/types";
import { OfflineSync } from "@/components/OfflineSync";
import { LearnView } from "./LearnView";
import styles from "./learn.module.css";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Learn");

/**
 * /learn (M3-04). Reads the learner (GET /me, cookies forwarded) and their course path. No session
 * or no enrolment yet → onboarding. `?lang=` picks between enrolled languages.
 */
export default async function LearnPage({ searchParams }: { searchParams: Promise<{ lang?: string | string[] }> }) {
  const { lang: requested } = await searchParams;
  if (!(await hasSessionCookie())) redirect("/start");

  const me = await apiGet<Me>("/v1/me", { session: true });
  if (!me.ok && me.status === 401) redirect("/start");
  if (!me.ok) return <LoadError />;

  const lang = pickLanguage(me.data.enrolments, typeof requested === "string" ? requested : null, me.data.settings.main_lang);
  if (!lang) redirect("/start");

  const [path, notes, phrase] = await Promise.all([
    apiGet<CoursePath>(`/v1/courses/${encodeURIComponent(lang)}/path`, { session: true }),
    apiGet<{ notifications: Notification[] }>("/v1/notifications", { session: true }),
    // The learner's local date picks it (their time zone), so the session goes along.
    apiGet<PhraseOfTheDay>(`/v1/courses/${encodeURIComponent(lang)}/phrase-of-the-day`, { session: true }),
  ]);
  if (!path.ok) return <LoadError />;

  return (
    <>
      <LearnView
        me={me.data}
        lang={lang}
        path={path.data}
        notifications={notes.ok ? notes.data.notifications : []}
        phrase={phrase.ok ? phrase.data : null}
      />
      <OfflineSync />
    </>
  );
}

function LoadError() {
  return (
    <main id="main" className={styles.error}>
      <h1 className={styles.unitTitle}>We couldn&apos;t load your path</h1>
      <Banner tone="error">The lesson service isn&apos;t answering right now. Your progress is safe.</Banner>
      <Link className="tk-btn tk-btn-primary" href="/learn">
        Try again
      </Link>
    </main>
  );
}
