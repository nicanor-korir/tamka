import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { param, query, type RoleEventsPage } from "@/lib/admin/api";
import { adminLanguages } from "@/lib/admin/server";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { AdminProblem, AdminShell, LOGIN } from "../AdminShell";
import { AuditView } from "./AuditView";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Audit log · Admin");

type Params = Record<"lang" | "event" | "role" | "before", string | string[] | undefined>;

const EVENTS = ["invited", "declined", "granted", "revoked"];
const ROLES = ["reviewer", "lead", "admin"];

/** /admin/audit (A-01): `role_events`, filtered by `?lang=`, `?event=`, `?role=`; `?before=` pages back. */
export default async function AuditRoute({ searchParams }: { searchParams: Promise<Params> }) {
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const p = await searchParams;
  const filters = {
    lang: param(p.lang),
    event: EVENTS.includes(param(p.event)) ? param(p.event) : "",
    role: ROLES.includes(param(p.role)) ? param(p.role) : "",
  };
  const before = /^\d+$/.test(param(p.before)) ? param(p.before) : "";
  const [res, languages] = await Promise.all([
    apiGet<RoleEventsPage>(`/v1/admin/role-events${query({ ...filters, before })}`, { session: true }),
    adminLanguages(),
  ]);
  if (!res.ok) {
    if (res.status === 401) redirect(LOGIN);
    return <AdminProblem status={res.status} code={res.code} />;
  }
  return (
    <AdminShell current="audit">
      <AuditView page={res.data} filters={filters} languages={languages} before={before} />
    </AdminShell>
  );
}
