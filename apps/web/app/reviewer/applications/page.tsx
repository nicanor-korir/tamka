import { Banner } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import type { ApplicationsPage } from "@/lib/trust/applications";
import styles from "../reviewer.module.css";
import { ApplicationsDesk } from "./ApplicationsDesk";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Reviewer applications");

const LOGIN = "/save?intent=login";

/**
 * /reviewer/applications (P7): sign-ups from /reviewers/join for the languages you lead (admins:
 * every language). Invite or decline them; docs/05 → Reviewer applications. `?lang=` narrows it.
 */
export default async function ApplicationsRoute({ searchParams }: { searchParams: Promise<{ lang?: string | string[] }> }) {
  const params = await searchParams;
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const lang = typeof params.lang === "string" ? params.lang : "";
  const res = await apiGet<ApplicationsPage>(lang ? `/v1/reviewer/applications?lang=${encodeURIComponent(lang)}` : "/v1/reviewer/applications", { session: true });
  if (!res.ok) {
    if (res.status === 401) redirect(LOGIN);
    const text =
      res.status === 403 && res.code === "forbidden_role"
        ? "Applications are for lead reviewers and admins. If you lead a language, log in with that account."
        : res.status === 403
          ? "You're not a lead for that language. Pick one of yours."
          : "The review service isn't answering right now. Try again in a moment.";
    const href = res.status === 403 && res.code === "forbidden_role" ? "/reviewer" : "/reviewer/applications";
    return (
      <main id="main" className={styles.gate}>
        <h1 className={styles.gateTitle}>We couldn&apos;t open the applications</h1>
        <Banner tone="error">{text}</Banner>
        <Link className="tk-btn tk-btn-primary" href={href}>
          {href === "/reviewer" ? "Back to the review queue" : "Try again"}
        </Link>
      </main>
    );
  }
  return <ApplicationsDesk initial={res.data} lang={lang} />;
}
