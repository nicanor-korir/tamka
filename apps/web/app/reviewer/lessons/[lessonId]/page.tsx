import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Logo } from "@/components/Logo";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { languageName } from "@/lib/lesson/language";
import { privateMetadata } from "@/lib/seo";
import type { SignoffLesson } from "@/lib/trust/signoff";
import desk from "../../reviewer.module.css";
import { LessonSignoff } from "../LessonSignoff";
import { SignoffGate } from "../SignoffGate";
import styles from "../lessons.module.css";

export const metadata: Metadata = privateMetadata("Sign off a lesson");

/**
 * /reviewer/lessons/[lessonId] (R-14): every item of one lesson on one screen for its language's
 * lead, to keep, drop or fix each, then approve the lesson in one step (docs/07 → Signing off a
 * lesson). The lesson is server-rendered; the choices and the sign-off happen in LessonSignoff.
 */
export default async function LessonSignoffRoute({ params }: { params: Promise<{ lessonId: string }> }) {
  const { lessonId } = await params;
  if (!(await hasSessionCookie())) redirect("/save?intent=login");
  const res = await apiGet<SignoffLesson>(`/v1/reviewer/lessons/${encodeURIComponent(lessonId)}`, { session: true });
  if (!res.ok) return <SignoffGate status={res.status} code={res.code} />;
  const lesson = res.data;
  const name = languageName(lesson.lang);
  const back = `/reviewer/lessons?lang=${encodeURIComponent(lesson.lang)}`;
  return (
    <div className={desk.page}>
      <header className={desk.top}>
        <div className={`${desk.container} ${desk.topInner}`}>
          <Logo size="sm" href="/learn" />
          <span className={desk.role}>{name} lead</span>
          <Link className="tk-btn" href={back}>
            All lessons
          </Link>
        </div>
      </header>
      <main id="main" className={`${desk.container} ${styles.main}`}>
        <div className={styles.head}>
          <p className={styles.crumbs}>
            {name} · Unit {lesson.unit_position}: {lesson.unit_title}
          </p>
          <h1 className={styles.title}>
            Lesson {lesson.position}: {lesson.title}
          </h1>
          <p className={styles.lede}>
            Every item of the lesson is below, as learners will see it. Keep the ones that are right, drop the ones that aren&apos;t (with a reason),
            or fix one on the desk. Then approve the lesson: each item is recorded as your own decision.
          </p>
        </div>
        <LessonSignoff lesson={lesson} backHref={back} />
      </main>
    </div>
  );
}
