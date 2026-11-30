import type { Metadata } from "next";
import { redirect } from "next/navigation";
import type { AudioPage } from "@/lib/admin/api";
import { adminLanguages } from "@/lib/admin/server";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { AdminProblem, AdminShell, LOGIN } from "../AdminShell";
import { AudioView } from "./AudioView";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Audio · Admin");

/** /admin/audio (A-01): clips by source, and old browser recordings to transcode to Opus. */
export default async function AudioRoute() {
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const [res, languages] = await Promise.all([apiGet<AudioPage>("/v1/admin/audio", { session: true }), adminLanguages()]);
  if (!res.ok) {
    if (res.status === 401) redirect(LOGIN);
    return <AdminProblem status={res.status} code={res.code} />;
  }
  return (
    <AdminShell current="audio">
      <AudioView audio={res.data} languages={languages} />
    </AdminShell>
  );
}
