/**
 * R-13 (owner decision 14): blind A/B listening tests (docs/05-API.md → Admin → Listening tests,
 * Listen). Admin types and writes for /admin/listening, and the listener's calls for /listen/[token]
 * (no account: the token in the link is the credential, so no session and no CSRF header).
 * Kept out of the lesson player's imports.
 */
import { API_BASE, APP_VERSION_HEADER, CSRF_COOKIE, asApiError, postJson, postPublic, readCookie } from "@/lib/api/client";

export type Pick = "A" | "B" | "unsure";

export interface ListeningTestSummary {
  id: string;
  lang: string;
  title: string;
  status: "open" | "closed";
  created_at: string;
  closed_at: string | null;
  pairs: number;
  invites: number;
  active_invites: number;
  /** Invites that answered at least one pair. */
  listeners: number;
}

export interface ListeningTestsPage {
  tests: ListeningTestSummary[];
  max_mb: number;
  max_pairs: number;
  max_invites: number;
}

export interface InviteRow {
  id: string;
  label: string;
  status: "active" | "expired" | "revoked" | "closed";
  created_at: string;
  expires_at: string;
  first_seen_at: string | null;
  answered: number;
}

export interface Rate {
  /** Listeners who answered (unsure included). */
  n: number;
  spotted: number;
  fooled: number;
  unsure: number;
  spotted_rate: number | null;
  ci_low: number | null;
  ci_high: number | null;
}

export interface PairResult extends Rate {
  id: string;
  pair_key: string;
  text: string;
  system: string;
}

export interface SystemResult extends Rate {
  system: string;
  pairs: number;
}

export interface ListeningTestDetail {
  test: ListeningTestSummary;
  invites: InviteRow[];
  results: { listeners: number; pairs: PairResult[]; systems: SystemResult[] };
}

export interface NewInvite {
  id: string;
  label: string;
  url: string;
  expires_at: string;
}

export interface ListenPair {
  id: string;
  text: string;
  a_url: string;
  b_url: string;
  picked: Pick | null;
}

export interface ListenPage {
  title: string;
  lang: string;
  expires_at: string;
  pairs: ListenPair[];
  answered: number;
  total: number;
}

/** Upload a bundle (`eval_voice --bundle`); the body is the zip itself, with the CSRF header. */
export async function uploadBundle(zip: Blob): Promise<ListeningTestSummary> {
  const res = await fetch(`${API_BASE}/admin/listening`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/zip", "X-CSRF-Token": readCookie(CSRF_COOKIE) ?? "", "X-App-Version": APP_VERSION_HEADER },
    body: zip,
  });
  if (!res.ok) throw await asApiError(res);
  return (await res.json()) as ListeningTestSummary;
}

export const createInvites = (testId: string, count: number, expiresDays: number) =>
  postJson<{ invites: NewInvite[] }>(`/admin/listening/${testId}/invites`, { count, expires_days: expiresDays });

export const revokeInvite = (testId: string, inviteId: string) => postJson<InviteRow>(`/admin/listening/${testId}/invites/${inviteId}/revoke`, {});

export const closeTest = (testId: string) => postJson<ListeningTestSummary>(`/admin/listening/${testId}/close`, {});

/** Delete a test with its answers and clips (e.g. a speaker withdrew their consent). */
export async function deleteTest(testId: string): Promise<{ deleted_clips: number }> {
  const res = await fetch(`${API_BASE}/admin/listening/${testId}`, {
    method: "DELETE",
    credentials: "same-origin",
    headers: { "X-CSRF-Token": readCookie(CSRF_COOKIE) ?? "", "X-App-Version": APP_VERSION_HEADER },
  });
  if (!res.ok) throw await asApiError(res);
  return (await res.json()) as { deleted_clips: number };
}

/** The listener's page (no session cookie needed; `same-origin` sends none they don't have). */
export async function getListenPage(token: string): Promise<ListenPage> {
  const res = await fetch(`${API_BASE}/listen/${encodeURIComponent(token)}`, { credentials: "omit", headers: { Accept: "application/json" } });
  if (!res.ok) throw await asApiError(res);
  return (await res.json()) as ListenPage;
}

export const sendAnswer = (token: string, pairId: string, picked: Pick) =>
  postPublic<{ answered: number; total: number }>(`/listen/${encodeURIComponent(token)}/answers`, { pair_id: pairId, picked });

/** "75%" or "–" when nobody decided. */
export function percent(rate: number | null): string {
  return rate === null ? "–" : `${Math.round(rate * 100)}%`;
}

/** "45–95%" (Wilson 95%), or "–". */
export function interval(r: Rate): string {
  return r.ci_low === null || r.ci_high === null ? "–" : `${Math.round(r.ci_low * 100)}–${Math.round(r.ci_high * 100)}%`;
}

/** What a result means, in words, for the admin. */
export function verdict(r: Rate): string {
  const decided = r.spotted + r.fooled;
  if (decided === 0) return "No answers yet";
  if (r.ci_low !== null && r.ci_low > 0.5) return "Listeners can tell which one is real";
  if (r.ci_high !== null && r.ci_high < 0.5) return "Listeners pick the synthetic clip as real";
  return "Listeners can't reliably tell (more listeners narrow this)";
}

export const INVITE_STATUS: Record<InviteRow["status"], string> = {
  active: "Active",
  expired: "Expired",
  revoked: "Revoked",
  closed: "Test closed",
};
