import { Banner } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { pickLanguage } from "@/lib/learn/path";
import type { Me } from "@/lib/learn/types";
import type { Progress } from "@/lib/progress/types";
import { parseSort, progressHref } from "@/lib/progress/view";
import { ProgressView } from "./ProgressView";
import styles from "./progress.module.css";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Progress");

type Params = { lang?: string | string[]; sort?: string | string[]; words?: string | string[] };

/**
 * /progress (M8-02). Same language rule as /learn: `?lang=` if enrolled, else the newest
 * enrolment; no session or no enrolment → onboarding. Guests see their own progress (it lives in
 * their guest session on the server) with a "Save your progress" prompt. Server-rendered, no
 * client JS: sorting and "Show all" are links.
 */
export default async function ProgressPage({ searchParams }: { searchParams: Promise<Params> }) {
  const params = await searchParams;
  if (!(await hasSessionCookie())) redirect("/start");

  const me = await apiGet<Me>("/v1/me", { session: true });
  if (!me.ok && me.status === 401) redirect("/start");
  if (!me.ok) return <LoadError />;

  const lang = pickLanguage(me.data.enrolments, typeof params.lang === "string" ? params.lang : null, me.data.settings.main_lang);
  if (!lang) redirect("/start");

  const progress = await apiGet<Progress>(`/v1/me/progress?lang=${encodeURIComponent(lang)}`, { session: true });
  if (!progress.ok) return <LoadError lang={lang} />;

  return (
    <ProgressView
      me={me.data}
      progress={progress.data}
      sort={parseSort(params.sort)}
      allWords={params.words === "all"}
    />
  );
}

function LoadError({ lang }: { lang?: string }) {
  return (
    <main id="main" className={styles.error}>
      <h1 className={styles.title}>We couldn&apos;t load your progress</h1>
      <Banner tone="error">The progress service isn&apos;t answering right now. Your progress is safe.</Banner>
      <Link className="tk-btn tk-btn-primary" href={lang ? progressHref(lang) : "/progress"}>
        Try again
      </Link>
    </main>
  );
}
