import { Banner } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { apiGet } from "@/lib/api-server";
import { lessonSource } from "@/lib/lesson/source";
import type { LessonPayload } from "@/lib/lesson/types";
import { LessonPlayer } from "./LessonPlayer";
import styles from "./lesson.module.css";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Lesson");

/** /lesson/[id]: fetches the lesson on the server, then hands it to the client player. */
export default async function LessonPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  // Session cookies forwarded: an unfinished run of this lesson resumes where the learner left off.
  const res = await apiGet<LessonPayload>(`/v1/lessons/${encodeURIComponent(id)}`, { session: true });
  if (!res.ok && res.status === 404) notFound();
  if (!res.ok) {
    return (
      <main id="main" className={styles.shell}>
        <div className={styles.body}>
          <h1 className={styles.prompt}>We couldn&apos;t load this lesson</h1>
          <Banner tone="error">The lesson service isn&apos;t answering right now. Your progress is safe.</Banner>
          <Link className="tk-btn tk-btn-primary tk-btn-block" href={`/lesson/${encodeURIComponent(id)}`}>
            Try again
          </Link>
        </div>
      </main>
    );
  }
  // Keyed by lesson so navigating between lessons starts a fresh run.
  return <LessonPlayer key={res.data.lesson.id} source={lessonSource(res.data)} />;
}
