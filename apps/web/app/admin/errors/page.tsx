import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { param, query } from "@/lib/admin/api";
import { periodOf, type ErrorsPage } from "@/lib/admin/usage";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { AdminProblem, AdminShell, LOGIN } from "../AdminShell";
import { ErrorsView } from "./ErrorsView";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Errors · Admin");

type Params = Record<"days" | "source", string | string[] | undefined>;

/** /admin/errors (M7-03): caught errors grouped by fingerprint; `?source=api|web`, `?days=30`. */
export default async function ErrorsRoute({ searchParams }: { searchParams: Promise<Params> }) {
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const p = await searchParams;
  const days = periodOf(param(p.days));
  const source = ["api", "web"].includes(param(p.source)) ? param(p.source) : "";
  const res = await apiGet<ErrorsPage>(`/v1/admin/errors${query({ days, source })}`, { session: true });
  if (!res.ok) {
    if (res.status === 401) redirect(LOGIN);
    return <AdminProblem status={res.status} code={res.code} />;
  }
  return (
    <AdminShell current="errors">
      <ErrorsView page={res.data} />
    </AdminShell>
  );
}
