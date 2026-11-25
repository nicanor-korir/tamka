/** Email magic-link sign-in (M3-06; docs/05-API.md → Session and auth). */
import { ApiError, postJson, postPublic } from "@/lib/api/client";

/** NFC, trimmed (CLAUDE.md rule 3). The API lower-cases and validates it properly. */
export const normaliseEmail = (raw: string): string => raw.normalize("NFC").trim();

/** A light client-side check so obvious typos get a fast answer; the API has the final say. */
export const looksLikeEmail = (email: string): boolean => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);

/** Always 204 for a well-formed email (no account enumeration). Starts a guest session if needed. */
export const requestMagicLink = (email: string): Promise<void> => postJson<void>("/auth/magic-link", { email });

export interface VerifyResult {
  /** M8-05: an account made by phone has no email; one with a phone has it masked (`+254 7•• ••• 678`). */
  user: { id: string; email?: string | null; phone_masked?: string | null };
  /** M8-03: the account is scheduled for deletion. No session was started; restoring it is offered. */
  scheduled_deletion?: { due_at: string };
}

/** One-time token from the email link. No CSRF header: the token is the credential. */
export const verifyMagicLink = (token: string): Promise<VerifyResult> => postPublic<VerifyResult>("/auth/verify", { token });

/** What to tell the learner when asking for a link fails. */
export function magicLinkErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "rate_limited") return "You've asked for a few links already. Wait a little while, then try again.";
    if (error.code === "validation_error") return "That email address doesn't look right. Check it and try again.";
    if (error.code === "email_unavailable") return "We couldn't send the email just now. Try again in a minute.";
  }
  return "We couldn't send your link. Check your connection and try again.";
}

/**
 * Where to go after signing in: `next` if it is a path on this site (one leading slash, no scheme
 * or host, no backslash), else /learn. Stops a crafted link from sending people elsewhere.
 * S-01: also no control characters, and the path is resolved the way the browser will resolve it
 * (`/..//evil.example` normalises to `//evil.example`, a host), then must still be a plain path
 * on this origin.
 */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || /[\\\s\u0000-\u001f\u007f]/.test(next) || next.length > 200) return "/learn";
  const base = "https://tamka.invalid";
  let url: URL;
  try {
    url = new URL(next, base);
  } catch {
    return "/learn";
  }
  if (url.origin !== base || url.pathname.startsWith("//")) return "/learn";
  return `${url.pathname}${url.search}${url.hash}`;
}
