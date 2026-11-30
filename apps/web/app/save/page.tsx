import type { Metadata } from "next";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { pickLanguage } from "@/lib/learn/path";
import type { CoursePath, Me } from "@/lib/learn/types";
import { phoneOption, type SignInMethods } from "@/lib/phone";
import { SaveProgress } from "./SaveProgress";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Save your progress");

/**
 * /save (M3-06 email magic link; M8-05 phone + SMS code once the API has a provider, Google is v2).
 * Shows the learner's streak, then the ways to sign in. `?intent=login` is the landing page's
 * "Log in"; `?intent=phone` is /settings' "Add a phone number" for a signed-in account.
 */
export default async function SavePage({ searchParams }: { searchParams: Promise<{ intent?: string | string[] }> }) {
  const { intent } = await searchParams;
  let me: Me | null = null;
  let streak = 0;
  const [methods, hasSession] = await Promise.all([apiGet<SignInMethods>("/v1/auth/methods"), hasSessionCookie()]);
  if (hasSession) {
    const res = await apiGet<Me>("/v1/me", { session: true });
    if (res.ok) me = res.data;
    const lang = me ? pickLanguage(me.enrolments) : null;
    if (lang) {
      const path = await apiGet<CoursePath>(`/v1/courses/${encodeURIComponent(lang)}/path`, { session: true });
      if (path.ok) streak = path.data.stats.streak_days;
    }
  }
  const user = me?.kind === "user" ? me : null;
  return (
    <SaveProgress
      streak={streak}
      signedInAs={user ? (user.email ?? user.phone_masked ?? "") : null}
      login={intent === "login"}
      phone={phoneOption(methods.ok ? methods.data : null)}
      addPhone={intent === "phone" && !!user && !user.phone_masked}
    />
  );
}
