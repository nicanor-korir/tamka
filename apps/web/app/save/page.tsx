import type { Metadata } from "next";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { pickLanguage } from "@/lib/learn/path";
import type { CoursePath, Me } from "@/lib/learn/types";
import { SaveProgress } from "./SaveProgress";

export const metadata: Metadata = { title: "Save your progress · Tamka" };

/**
 * /save (M3-06, email only in the MVP; phone and Google are v2). Shows the learner's streak, then
 * asks for an email to send a magic link to. `?intent=login` is the landing page's "Log in".
 */
export default async function SavePage({ searchParams }: { searchParams: Promise<{ intent?: string | string[] }> }) {
  const { intent } = await searchParams;
  let me: Me | null = null;
  let streak = 0;
  if (await hasSessionCookie()) {
    const res = await apiGet<Me>("/v1/me", { session: true });
    if (res.ok) me = res.data;
    const lang = me ? pickLanguage(me.enrolments) : null;
    if (lang) {
      const path = await apiGet<CoursePath>(`/v1/courses/${encodeURIComponent(lang)}/path`, { session: true });
      if (path.ok) streak = path.data.stats.streak_days;
    }
  }
  return <SaveProgress streak={streak} signedInAs={me?.kind === "user" ? (me.email ?? "") : null} login={intent === "login"} />;
}
