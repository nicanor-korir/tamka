import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { param, query, type ReviewerQuality } from "@/lib/admin/api";
import { adminLanguages } from "@/lib/admin/server";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { AdminProblem, AdminShell, LOGIN } from "../AdminShell";
import { ReviewersView } from "./ReviewersView";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Reviewer quality · Admin");

/** /admin/reviewers (A-01): reviewer quality per language (`?lang=` narrows it). */
export default async function ReviewersRoute({ searchParams }: { searchParams: Promise<{ lang?: string | string[] }> }) {
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const lang = param((await searchParams).lang);
  const [res, languages] = await Promise.all([
    apiGet<{ reviewers: ReviewerQuality[] }>(`/v1/admin/reviewers${query({ lang })}`, { session: true }),
    adminLanguages(),
  ]);
  if (!res.ok) {
    if (res.status === 401) redirect(LOGIN);
    return <AdminProblem status={res.status} code={res.code} />;
  }
  return (
    <AdminShell current="reviewers">
      <ReviewersView reviewers={res.data.reviewers} lang={lang} languages={languages} />
    </AdminShell>
  );
}
