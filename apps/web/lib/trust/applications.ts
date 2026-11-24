/**
 * Reviewer applications (P7; docs/05-API.md → Reviewer applications): leads and admins invite or
 * decline people who offered to review on /reviewers/join. Browser calls go through the
 * same-origin proxy. Kept out of lib/trust/api.ts so the lesson player never loads it.
 */
import { getJson, postJson } from "@/lib/api/client";

export interface ApplicationLanguage {
  code: string;
  name: string;
  pending: number;
}

export interface Application {
  id: number;
  lang: string;
  /** The whole address for admins; masked (`wa•••@example.com`) for leads. */
  email: string;
  email_masked: boolean;
  proficiency: "native" | "fluent" | null;
  dialect: string | null;
  note: string | null;
  can_record: boolean;
  created_at: string;
  contacted_at: string | null;
  already_reviewer: boolean;
}

export interface ReviewerAgreement {
  lang: string;
  reviewer: string;
  you: boolean;
  is_lead: boolean;
  approvals: number;
  /** Approvals someone else later rejected, or corrected, at the same revision. */
  overturned: number;
}

export interface ApplicationsPage {
  languages: ApplicationLanguage[];
  can_invite_lead: boolean;
  applications: Application[];
  reviewers: ReviewerAgreement[];
}

export type InviteRole = "reviewer" | "lead";

export interface InviteOut {
  id: number;
  lang: string;
  role: InviteRole;
  emailed: boolean;
}

export interface DeclineOut {
  id: number;
  lang: string;
  emailed: boolean;
}

export function getApplications(lang?: string): Promise<ApplicationsPage> {
  return getJson<ApplicationsPage>(lang ? `/reviewer/applications?lang=${encodeURIComponent(lang)}` : "/reviewer/applications");
}

export function inviteApplicant(id: number, role: InviteRole): Promise<InviteOut> {
  return postJson<InviteOut>(`/reviewer/applications/${id}/invite`, { role });
}

export function declineApplicant(id: number, sendEmail: boolean): Promise<DeclineOut> {
  return postJson<DeclineOut>(`/reviewer/applications/${id}/decline`, { send_email: sendEmail });
}

export const PROFICIENCY_LABEL: Record<"native" | "fluent", string> = {
  native: "Native speaker",
  fluent: "Fluent, not native",
};

/** "Signed up 24 Nov 2026" in a stable, locale-free format (server and client agree). */
export function signedUp(iso: string): string {
  const d = new Date(iso);
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `Signed up ${d.getUTCDate()} ${months[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

/** What happened after Invite, in words (aria-live). */
export function inviteMessage(out: InviteOut, who: string, langName: string): string {
  const role = out.role === "lead" ? `a lead reviewer for ${langName}` : `a ${langName} reviewer`;
  return out.emailed
    ? `${who} is now ${role}. We've emailed them a sign-in link that opens the reviewer desk.`
    : `${who} is now ${role}, but the invitation email didn't go out. Their sign-up stays here: try Invite again later.`;
}

/** What happened after Decline, in words (aria-live). */
export function declineMessage(out: DeclineOut, who: string, asked: boolean): string {
  if (!asked) return `Declined ${who}. Their details are deleted; no email was sent.`;
  return out.emailed
    ? `Declined ${who}. We've sent them a polite email and deleted their details.`
    : `Declined ${who} and deleted their details, but the email didn't go out.`;
}

/**
 * A reviewer's agreement line: "3 of 40 approvals later rejected or corrected (8%)". The share is
 * shown from 10 approvals; below that, counts only.
 */
export function agreementLine(r: Pick<ReviewerAgreement, "approvals" | "overturned">): string {
  if (r.approvals === 0) return "No approvals yet";
  const base = `${r.overturned} of ${r.approvals} ${r.approvals === 1 ? "approval" : "approvals"} later rejected or corrected`;
  return r.approvals >= 10 ? `${base} (${Math.round((100 * r.overturned) / r.approvals)}%)` : base;
}
