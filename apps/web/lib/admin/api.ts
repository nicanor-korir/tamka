/**
 * The owner's admin console (A-01; docs/05-API.md → Admin). Types for `/v1/admin/*` and the
 * browser-side writes (grant, revoke, transcode) through the same-origin proxy. Server Components
 * read with lib/api-server.ts. Kept out of the lesson player's imports.
 */
import { postJson } from "@/lib/api/client";

export type TrustKey = "verified" | "pending_review" | "rejected" | "ai_generated";
export type TrustCounts = Record<TrustKey, number>;

export interface LanguageHealth {
  code: string;
  name: string;
  status: string;
  lexemes: TrustCounts;
  items: TrustCounts;
  open_tasks: { items: number; words: number };
  pending_candidates: number;
  audio: { needs_audio: number; native: number; synthetic: number; none: number };
  reviewers: { leads: number; regular: number };
  decisions_7d: number;
  applications: number;
}

export interface Overview {
  languages: LanguageHealth[];
  window_days: number;
  generated_at: string;
}

export interface Status {
  version: string;
  env: string;
  git_sha: string | null;
  migration: string | null;
  latest_eval_run: { id: string; created_at: string; git_sha: string } | null;
  latest_probe_run: { id: string; created_at: string; model: string } | null;
}

export interface PersonLanguage {
  lang: string;
  dialect: string;
  is_lead: boolean;
}

export interface Person {
  id: string;
  email: string | null;
  created_at: string;
  roles: Array<"reviewer" | "admin">;
  languages: PersonLanguage[];
  last_decision_at: string | null;
  you: boolean;
  /** M8-03: scheduled for deletion, final on this date. */
  deletion_due_at?: string | null;
}

/** GET /v1/admin/deletions (M8-03): accounts scheduled for deletion, soonest first. */
export interface ScheduledDeletion {
  user_id: string;
  email: string | null;
  requested_at: string;
  due_at: string;
  roles: Array<"reviewer" | "admin">;
}

export interface DeletionsPage {
  scheduled: ScheduledDeletion[];
  final_action: "retain" | "anonymise";
  grace_days: number;
}

export interface PeoplePage {
  people: Person[];
  total: number;
  limit: number;
  offset: number;
  q: string;
}

export type ConsoleRole = "reviewer" | "lead" | "admin";

export interface RoleChange {
  changed: boolean;
  created_account: boolean;
  person: Person;
}

export interface RoleEvent {
  id: number;
  event: "invited" | "declined" | "granted" | "revoked";
  role: ConsoleRole;
  lang: string | null;
  /** `deleted`: a deleted account's tombstone (M8-03). */
  user: { id: string; email: string | null; deleted?: boolean } | null;
  actor: { id: string; email: string | null; deleted?: boolean } | null;
  emailed: boolean;
  created_at: string;
}

export interface RoleEventsPage {
  events: RoleEvent[];
  next_before: number | null;
}

export interface ReviewerQuality {
  user_id: string;
  email: string | null;
  /** The reviewer deleted their account (M8-03); their decisions stay, without a name. */
  deleted?: boolean;
  lang: string;
  is_lead: boolean;
  decisions: number;
  approvals: number;
  overturned: number;
  last_active: string | null;
}

export interface ClipCount {
  source: "native" | "synthetic";
  listen_status: string | null;
  clips: number;
}

export interface OldClip {
  id: string;
  source: "native" | "synthetic";
  lang: string | null;
  target_kind: "item" | "lexeme";
  target_id: string;
  format: string;
  created_at: string;
}

export interface AudioPage {
  by_source: ClipCount[];
  total: number;
  opus: number;
  not_opus: number;
  old_clips: OldClip[];
  listed: number;
  transcode_max: number;
}

export interface TranscodeResult {
  id: string;
  outcome: "transcoded" | "would_transcode" | "skipped";
  old_key: string;
  new_key: string | null;
  old_bytes: number | null;
  new_bytes: number | null;
  reason: string | null;
}

export interface TranscodeOut {
  results: TranscodeResult[];
  remaining: number;
}

export interface GrantBody {
  email: string;
  role: ConsoleRole;
  lang?: string;
  dialect?: string;
}

export interface RevokeBody {
  user_id: string;
  role: ConsoleRole;
  lang?: string;
}

export const grantRole = (body: GrantBody): Promise<RoleChange> => postJson<RoleChange>("/admin/roles/grant", body);
export const revokeRole = (body: RevokeBody): Promise<RoleChange> => postJson<RoleChange>("/admin/roles/revoke", body);
export const restoreDeletedAccount = (userId: string): Promise<{ restored: boolean }> =>
  postJson<{ restored: boolean }>(`/admin/deletions/${encodeURIComponent(userId)}/restore`, {});
export const transcodeClips = (limit: number, dryRun: boolean): Promise<TranscodeOut> =>
  postJson<TranscodeOut>("/admin/audio/transcode", { limit, dry_run: dryRun });

/** The public repository: the nightly export, backups and deploys are GitHub Actions and docs there. */
export const REPO_URL = "https://github.com/nicanor-korir/tamka";
export const EXPORT_WORKFLOW_URL = `${REPO_URL}/actions/workflows/export-reviews.yml`;
export const BACKUPS_DOC_URL = `${REPO_URL}/blob/main/docs/11-DEPLOYMENT.md#backups-and-restore-p1`;
export const DEPLOY_WORKFLOW_URL = `${REPO_URL}/actions/workflows/deploy-staging.yml`;

export const ROLE_LABEL: Record<ConsoleRole, string> = { reviewer: "Reviewer", lead: "Lead reviewer", admin: "Admin" };

export const EVENT_LABEL: Record<RoleEvent["event"], string> = {
  invited: "Invited",
  declined: "Declined",
  granted: "Granted",
  revoked: "Revoked",
};

export const TRUST_LABEL: Record<TrustKey, string> = {
  verified: "Verified",
  pending_review: "Pending review",
  rejected: "Rejected",
  ai_generated: "AI-generated",
};

/** The first value of a search param, trimmed ("" when missing). */
export function param(value: string | string[] | undefined): string {
  return (typeof value === "string" ? value : (value?.[0] ?? "")).trim();
}

/** A query string from the non-empty entries ("" when there are none). */
export function query(entries: Record<string, string | number | null | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(entries)) if (v !== null && v !== undefined && v !== "") q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : "";
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const pad = (n: number) => String(n).padStart(2, "0");

/** "24 Nov 2026" (UTC, so the server and the browser agree). */
export function day(iso: string | null): string {
  if (!iso) return "Never";
  const d = new Date(iso);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

/** "24 Nov 2026, 14:05 UTC". */
export function moment(iso: string): string {
  const d = new Date(iso);
  return `${day(iso)}, ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())} UTC`;
}

/** A sha shortened for display ("0123456"); the full one stays in the link. */
export const shortSha = (sha: string): string => sha.slice(0, 7);

/** "Kiswahili (lead)" / "Nandi · nandi" (the dialect only when it isn't the default). */
export function languageLabel(l: PersonLanguage, name: (code: string) => string): string {
  const dialect = l.dialect !== "standard" ? ` · ${l.dialect}` : "";
  return `${name(l.lang)}${dialect}${l.is_lead ? " (lead)" : ""}`;
}

/** "3 of 40 later rejected or corrected (8%)": the share from 10 approvals, as on /reviewer/applications. */
export function overturnedLine(r: Pick<ReviewerQuality, "approvals" | "overturned">): string {
  if (r.approvals === 0) return "No approvals yet";
  const base = `${r.overturned} of ${r.approvals}`;
  return r.approvals >= 10 ? `${base} (${Math.round((100 * r.overturned) / r.approvals)}%)` : base;
}

/** What a grant did, in words (aria-live). */
export function grantMessage(out: RoleChange, role: ConsoleRole, langName: string | null): string {
  const who = out.person.email ?? "That account";
  const what = role === "admin" ? "an admin" : role === "lead" ? `a lead reviewer for ${langName}` : `a ${langName} reviewer`;
  if (!out.changed) return `${who} is already ${what}. Nothing changed.`;
  const created = out.created_account ? " Tamka created an account for this email: they sign in with it at /save." : "";
  return `${who} is now ${what}.${created}`;
}

/** What a revoke did, in words (aria-live). */
export function revokeMessage(out: RoleChange, what: string): string {
  const who = out.person.email ?? "That account";
  return out.changed ? `Removed ${what} from ${who}.` : `${who} didn't have ${what}. Nothing changed.`;
}

/** The listen status of a clip count, in words. */
export function clipLabel(c: Pick<ClipCount, "source" | "listen_status">): string {
  if (c.source === "native") return "Native recordings";
  switch (c.listen_status) {
    case "pending":
      return "Synthetic, waiting for a listen check";
    case "approved":
      return "Synthetic, approved (served)";
    case "rejected":
      return "Synthetic, rejected";
    case "retired":
      return "Synthetic, retired";
    default:
      return "Synthetic";
  }
}

/** One transcode result, in words. */
export function transcodeLine(r: TranscodeResult): string {
  const size = (b: number | null) => (b === null ? "?" : `${(b / 1024).toFixed(1)} KB`);
  if (r.outcome === "skipped") {
    const why: Record<string, string> = {
      no_target: "its item or word is gone",
      object_missing: "the file is missing or unreadable",
      invalid_audio: "ffmpeg couldn't read it",
      recording_too_long: "it's longer than 15 s",
      transcoder_busy: "the transcoder was busy (try again)",
      transcoder_unavailable: "ffmpeg isn't available on the server",
    };
    return `Skipped ${r.old_key}: ${why[r.reason ?? ""] ?? r.reason ?? "unknown"}`;
  }
  const verb = r.outcome === "would_transcode" ? "Would convert" : "Converted";
  return `${verb} ${r.old_key} (${size(r.old_bytes)}) to Opus (${size(r.new_bytes)})`;
}

/** The summary after Transcode (aria-live). */
export function transcodeSummary(out: TranscodeOut, dryRun: boolean): string {
  const done = out.results.filter((r) => r.outcome !== "skipped").length;
  const skipped = out.results.length - done;
  const left = `${out.remaining} ${out.remaining === 1 ? "clip is" : "clips are"} still not Opus.`;
  if (out.results.length === 0) return `Nothing to convert. ${left}`;
  const head = dryRun ? `Dry run: ${done} would be converted` : `Converted ${done}`;
  return `${head}${skipped ? `, ${skipped} skipped` : ""}. ${left}`;
}
