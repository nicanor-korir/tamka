/**
 * The owner's admin console (A-01; docs/05-API.md → Admin). Types for `/v1/admin/*` and the
 * browser-side writes (grant, revoke, transcode) through the same-origin proxy. Server Components
 * read with lib/api-server.ts. Kept out of the lesson player's imports.
 */
import { API_BASE, APP_VERSION_HEADER, CSRF_COOKIE, asApiError, postJson, readCookie } from "@/lib/api/client";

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

/** A8 (C-01): how a nightly job (the backup, the review export) last reported (`ops_heartbeats`). */
export interface JobHeartbeat {
  job: "backup" | "export";
  last_run_at: string | null;
  last_ok: boolean | null;
  detail: string | null;
  last_ok_at: string | null;
  hours_since_ok: number | null;
  /** No successful run in the last `stale_after_hours` (or never): shown red. */
  stale: boolean;
}

export interface Status {
  version: string;
  env: string;
  git_sha: string | null;
  migration: string | null;
  latest_eval_run: { id: string; created_at: string; git_sha: string } | null;
  latest_probe_run: { id: string; created_at: string; model: string } | null;
  /** A8 (C-01): the nightly backup and review export. Missing from an older API. */
  jobs?: JobHeartbeat[];
  stale_after_hours?: number;
  checked_at?: string | null;
}

export interface PersonLanguage {
  lang: string;
  dialect: string;
  is_lead: boolean;
  /** A4 (C-01): the dialect or area they gave when they signed up, in their own words. */
  area?: string | null;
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
  /** A6 (grant): true sent, false the email failed (the grant stands), null/absent not sent. */
  emailed?: boolean | null;
  /** A7 (revoke of a language): it was their last one, so the reviewer role went too. */
  role_removed?: boolean;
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
  /** R-11: may this admin import studio recordings (voice consent with credit), and limits. */
  studio: StudioImportInfo;
}

export interface StudioImportInfo {
  consent: boolean;
  credit_name: string | null;
  imported: number;
  max_mb: number;
  max_clips: number;
}

export interface StudioClip {
  line_id: string;
  lexeme_id: string | null;
  text: string | null;
  /** R-13: "sentence" = a corpus line; it becomes a pending phrase for review. */
  kind?: "word" | "sentence";
  /** A sentence whose pending phrase this import created. */
  created?: boolean;
  outcome: "imported" | "replaced" | "skipped";
  reason: string | null;
  detail: string | null;
}

export interface StudioImportOut {
  speaker: string;
  lang: string;
  imported: number;
  replaced: number;
  skipped: number;
  /** R-13: pending phrases made from corpus sentences (reviewed like any new word). */
  phrases_created?: number;
  results: StudioClip[];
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
  /** A6 (C-01): email them a sign-in link (default on in the form). */
  send_email?: boolean;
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

/**
 * R-11: upload the zip `python -m tamka_voices.studio export-clips` wrote. The body is the zip itself
 * (with the CSRF header); the server checks and transcodes every clip, which can take a minute.
 */
export async function importStudioClips(zip: Blob, replaceExisting: boolean): Promise<StudioImportOut> {
  const q = replaceExisting ? "?replace_existing=true" : "";
  const res = await fetch(`${API_BASE}/admin/audio/studio-import${q}`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/zip", "X-CSRF-Token": readCookie(CSRF_COOKIE) ?? "", "X-App-Version": APP_VERSION_HEADER },
    body: zip,
  });
  if (!res.ok) throw await asApiError(res);
  return (await res.json()) as StudioImportOut;
}

const STUDIO_REASONS: Record<string, string> = {
  bad_entry: "the manifest entry is incomplete",
  duplicate: "the word is in the zip twice",
  unknown_word: "no such word in Tamka",
  wrong_language: "the word is in another language",
  text_changed: "the word is written differently now; record it again",
  missing_file: "the WAV isn't in the zip",
  sha256_mismatch: "the WAV doesn't match its checksum",
  invalid_wav: "the WAV failed the studio's checks",
  already_imported: "already in Tamka",
  has_native_clip: "it has a native recording already",
  invalid_audio: "ffmpeg couldn't read it",
  recording_too_long: "longer than 15 s",
  transcoder_busy: "the transcoder was busy (import again)",
  transcoder_unavailable: "ffmpeg isn't available on the server",
  text_in_lexicon: "the sentence is in the lexicon already",
  sentence_text_changed: "imported earlier with other text; correct it in the reviewer desk",
};

/** One imported clip, in words. */
export function studioClipLine(c: StudioClip): string {
  const what = c.text ? `${c.text} (${c.lexeme_id ?? c.line_id})` : (c.lexeme_id ?? c.line_id);
  if (c.outcome === "skipped") {
    const why = STUDIO_REASONS[c.reason ?? ""] ?? c.reason ?? "skipped";
    return `Skipped ${what}: ${why}${c.detail ? ` (${c.detail})` : ""}`;
  }
  if (c.kind === "sentence") {
    return `${c.created ? "New pending phrase" : c.outcome === "replaced" ? "Replaced the take of" : "Imported"} ${what}`;
  }
  return `${c.outcome === "replaced" ? "Replaced" : "Imported"} ${what}`;
}

/** The summary after an import (aria-live). */
export function studioSummary(out: StudioImportOut): string {
  const phrases = out.phrases_created ? ` ${out.phrases_created} new phrases wait for review.` : "";
  return `${out.imported} imported, ${out.replaced} replaced, ${out.skipped} skipped.${phrases}`;
}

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

/** A4 (C-01): "Area: Kapsabet" when they gave one at sign-up, else "". */
export const areaLabel = (l: Pick<PersonLanguage, "area">): string => (l.area ? `Area: ${l.area}` : "");

/** "3 of 40 later rejected or corrected (8%)": the share from 10 approvals, as on /reviewer/applications. */
export function overturnedLine(r: Pick<ReviewerQuality, "approvals" | "overturned">): string {
  if (r.approvals === 0) return "No approvals yet";
  const base = `${r.overturned} of ${r.approvals}`;
  return r.approvals >= 10 ? `${base} (${Math.round((100 * r.overturned) / r.approvals)}%)` : base;
}

/** What a grant did, in words (aria-live). A6: whether the sign-in link went out. */
export function grantMessage(out: RoleChange, role: ConsoleRole, langName: string | null): string {
  const who = out.person.email ?? "That account";
  const what = role === "admin" ? "an admin" : role === "lead" ? `a lead reviewer for ${langName}` : `a ${langName} reviewer`;
  if (!out.changed) return `${who} is already ${what}. Nothing changed.`;
  const created = out.created_account ? " Tamka created an account for this email." : "";
  const mail =
    out.emailed === true
      ? " We emailed them a sign-in link (it works for 72 hours)."
      : out.emailed === false
        ? " We couldn't send the email: they can sign in with this address at /save."
        : out.created_account
          ? " They sign in with it at /save."
          : "";
  return `${who} is now ${what}.${created}${mail}`;
}

/** What a revoke did, in words (aria-live). A7: the last language takes the reviewer role with it. */
export function revokeMessage(out: RoleChange, what: string): string {
  const who = out.person.email ?? "That account";
  if (!out.changed) return `${who} didn't have ${what}. Nothing changed.`;
  const role = out.role_removed ? " That was their last language, so the reviewer role went too." : "";
  return `Removed ${what} from ${who}.${role}`;
}

export const JOB_LABEL: Record<JobHeartbeat["job"], string> = { backup: "Last backup", export: "Last review export to git" };

/** "5 hours ago" / "1 hour ago" / "less than an hour ago". */
export function hoursAgo(hours: number): string {
  if (hours < 1) return "less than an hour ago";
  return hours === 1 ? "1 hour ago" : `${hours} hours ago`;
}

/**
 * A8 (C-01): a nightly job's state in words, for /admin → Operations. `overdue` is the red state:
 * no successful run within the threshold (or never).
 */
export function jobSummary(j: JobHeartbeat, staleAfter = 36): { state: "ok" | "failed" | "overdue"; text: string } {
  const good = j.hours_since_ok === null ? null : `last good run ${hoursAgo(j.hours_since_ok)}`;
  if (j.last_run_at === null) return { state: "overdue", text: "Never reported. The job reports each run once this version is deployed." };
  if (j.stale) {
    const why = j.last_ok === false ? "the last run failed" : `no successful run in ${staleAfter} hours`;
    return { state: "overdue", text: `Overdue: ${why}${good ? `; ${good}` : ""}.` };
  }
  if (j.last_ok === false) return { state: "failed", text: `The last run failed${good ? `; ${good}` : ""}.` };
  return { state: "ok", text: `OK, ${good ?? "just now"}.` };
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
