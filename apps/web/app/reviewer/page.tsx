import { Banner } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Logo } from "@/components/Logo";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { QUEUE_LIMIT } from "@/lib/trust/api";
import type { ConsentStatus, Queue, TaskDetail } from "@/lib/trust/types";
import { ReviewerDesk } from "./ReviewerDesk";
import styles from "./reviewer.module.css";

export const metadata: Metadata = { title: "Reviewer · Tamka" };

const LOGIN = "/save?intent=login";

/**
 * /reviewer (M5-03). Reviewers only: no session or 401 → log in; 403 forbidden_role → explain.
 * `?lang=` narrows the queue to one of the reviewer's languages; `?task=` opens a task directly.
 */
export default async function ReviewerPage({ searchParams }: { searchParams: Promise<{ lang?: string | string[]; task?: string | string[] }> }) {
  const params = await searchParams;
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const lang = typeof params.lang === "string" ? params.lang : "";
  const q = new URLSearchParams({ limit: String(QUEUE_LIMIT) });
  if (lang) q.set("lang", lang);

  const queue = await apiGet<Queue>(`/v1/reviewer/queue?${q.toString()}`, { session: true });
  if (!queue.ok) {
    if (queue.status === 401) redirect(LOGIN);
    if (queue.status === 403 && queue.code === "forbidden_role") return <NotReviewer />;
    if (queue.status === 403) return <Problem text="You don't review that language. Pick one of yours." href="/reviewer" action="Open my queue" />;
    return <Problem text="The review service isn't answering right now. Nothing you decided is lost." href="/reviewer" action="Try again" />;
  }

  const wanted = typeof params.task === "string" ? params.task : (queue.data.tasks[0]?.id ?? null);
  const [task, voice] = await Promise.all([
    wanted ? apiGet<TaskDetail>(`/v1/reviewer/tasks/${encodeURIComponent(wanted)}`, { session: true }) : null,
    apiGet<ConsentStatus>("/v1/reviewer/voice-consent", { session: true }),
  ]);

  return <ReviewerDesk queue={queue.data} lang={lang} task={task?.ok ? task.data : null} voice={voice.ok ? voice.data : null} />;
}

function NotReviewer() {
  return (
    <main id="main" className={styles.gate}>
      <Logo size="sm" />
      <h1 className={styles.gateTitle}>Reviewing needs a reviewer account</h1>
      <p>
        Native speakers check every lesson before learners see it. If you&apos;ve been invited to review, log in with the email you were
        invited with.
      </p>
      <Link className="tk-btn tk-btn-primary" href={LOGIN}>
        Log in
      </Link>
      <Link className="tk-link" href="/learn">
        Back to learning
      </Link>
    </main>
  );
}

function Problem({ text, href, action }: { text: string; href: string; action: string }) {
  return (
    <main id="main" className={styles.gate}>
      <h1 className={styles.gateTitle}>We couldn&apos;t open the review queue</h1>
      <Banner tone="error">{text}</Banner>
      <Link className="tk-btn tk-btn-primary" href={href}>
        {action}
      </Link>
    </main>
  );
}
