import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import type { Overview, Status } from "@/lib/admin/api";
import { AdminProblem, AdminShell, LOGIN } from "./AdminShell";
import { OverviewView } from "./OverviewView";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Admin");

/**
 * /admin (A-01): the owner's console. Admins only: the API answers 403 to anyone else (checked on
 * every /v1/admin route), which shows a gate here; no session → log in.
 */
export default async function AdminPage() {
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const [overview, status] = await Promise.all([
    apiGet<Overview>("/v1/admin/overview", { session: true }),
    apiGet<Status>("/v1/admin/status", { session: true }),
  ]);
  if (!overview.ok) {
    if (overview.status === 401) redirect(LOGIN);
    return <AdminProblem status={overview.status} code={overview.code} />;
  }
  return (
    <AdminShell current="overview">
      <OverviewView overview={overview.data} status={status.ok ? status.data : null} />
    </AdminShell>
  );
}
