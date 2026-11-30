import type { Metadata } from "next";
import { privateMetadata } from "@/lib/seo";
import { redirect } from "next/navigation";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import type { ListeningTestsPage } from "@/lib/listening/api";
import { AdminProblem, AdminShell, LOGIN } from "../AdminShell";
import { ListeningView } from "./ListeningView";

export const metadata: Metadata = privateMetadata("Listening tests · Admin");

/** /admin/listening (R-13, owner decision 14): blind A/B tests and their listener invites. */
export default async function ListeningRoute() {
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const res = await apiGet<ListeningTestsPage>("/v1/admin/listening", { session: true });
  if (!res.ok) {
    if (res.status === 401) redirect(LOGIN);
    return <AdminProblem status={res.status} code={res.code} />;
  }
  return (
    <AdminShell current="listening">
      <ListeningView page={res.data} />
    </AdminShell>
  );
}
