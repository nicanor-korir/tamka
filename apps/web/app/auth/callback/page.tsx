import type { Metadata } from "next";
import { safeNext } from "@/lib/auth";
import { AuthCallback } from "./AuthCallback";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Signing in", { referrer: "no-referrer" });

/**
 * /auth/callback?token=… — the magic link from the email (M3-06). `next` (P7: the reviewer
 * invitation's `/reviewer?welcome=1`) is where to go after signing in: a path on this site only.
 */
export default async function AuthCallbackPage({ searchParams }: { searchParams: Promise<{ token?: string | string[]; next?: string | string[] }> }) {
  const { token, next } = await searchParams;
  return <AuthCallback token={typeof token === "string" && token.length > 0 ? token : null} next={safeNext(typeof next === "string" ? next : null)} />;
}
