import type { Metadata } from "next";
import { AuthCallback } from "./AuthCallback";

export const metadata: Metadata = { title: "Signing in · Tamka", referrer: "no-referrer" };

/** /auth/callback?token=… — the magic link from the email (M3-06). */
export default async function AuthCallbackPage({ searchParams }: { searchParams: Promise<{ token?: string | string[] }> }) {
  const { token } = await searchParams;
  return <AuthCallback token={typeof token === "string" && token.length > 0 ? token : null} />;
}
