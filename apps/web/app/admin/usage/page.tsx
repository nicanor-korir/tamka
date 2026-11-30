import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { param } from "@/lib/admin/api";
import { periodOf, type Usage } from "@/lib/admin/usage";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { AdminProblem, AdminShell, LOGIN } from "../AdminShell";
import { UsageView } from "./UsageView";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Usage · Admin");

/** /admin/usage (M7-03): product analytics and request metrics; `?days=30` for the last 30 days. */
export default async function UsageRoute({ searchParams }: { searchParams: Promise<Record<"days", string | string[] | undefined>> }) {
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const days = periodOf(param((await searchParams).days));
  const res = await apiGet<Usage>(`/v1/admin/usage?days=${days}`, { session: true });
  if (!res.ok) {
    if (res.status === 401) redirect(LOGIN);
    return <AdminProblem status={res.status} code={res.code} />;
  }
  return (
    <AdminShell current="usage">
      <UsageView usage={res.data} />
    </AdminShell>
  );
}
