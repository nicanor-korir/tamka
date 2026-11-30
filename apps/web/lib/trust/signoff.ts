/**
 * Lead lesson sign-off (R-14; docs/05 → Trust loop → Lesson sign-off): wire types, the browser
 * call and the pure helpers the pages use (tested in test/reviewer/signoff.test.tsx).
 */
import { postJson } from "@/lib/api/client";
import type { RejectReason, ReviewItem, TaskKind } from "./types";

export interface SignoffLessonSummary {
  id: string;
  position: number;
  title: string;
  items: number;
  pending: number;
  verified: number;
  rejected: number;
  signed: boolean;
}

export interface SignoffUnit {
  id: string;
  position: number;
  title: string;
  lessons: SignoffLessonSummary[];
}

/** GET /reviewer/lessons?lang= */
export interface SignoffList {
  lang: string;
  leads: string[];
  units: SignoffUnit[];
  lessons: number;
  signed: number;
}

export interface SignoffWord {
  id: string;
  text: string;
  gloss_en: string;
  trust: string;
  task_id: string | null;
}

export interface SignoffItem {
  item: ReviewItem;
  position: number;
  task_id: string | null;
  task_kind: TaskKind | null;
  decided_by_you: boolean;
  approvals: number;
  approvals_needed: number;
  reports: number;
  words: SignoffWord[];
}

/** GET /reviewer/lessons/{id} */
export interface SignoffLesson {
  id: string;
  title: string;
  position: number;
  unit_id: string;
  unit_title: string;
  unit_position: number;
  lang: string;
  title_lang: string;
  etag: string;
  items: SignoffItem[];
}

export interface SignoffReject {
  item_id: string;
  reasons: RejectReason[];
  note?: string;
}

export interface SignoffIn {
  etag: string;
  approve: string[];
  reject: SignoffReject[];
}

export type SignoffOutcome = "verified" | "approved" | "rejected" | "already_verified" | "already_rejected" | "already_decided";

export interface SignoffItemResult {
  item_id: string;
  outcome: SignoffOutcome;
  trust: string;
  approvals: number;
  approvals_needed: number;
  blocked_by: Array<{ lexeme_id: string; text: string; trust: string }>;
}

export interface SignoffOut {
  lesson_id: string;
  etag: string;
  verified: number;
  approved: number;
  rejected: number;
  unchanged: number;
  blocked: number;
  results: SignoffItemResult[];
}

export function signOff(lessonId: string, body: SignoffIn): Promise<SignoffOut> {
  return postJson<SignoffOut>(`/reviewer/lessons/${encodeURIComponent(lessonId)}/signoff`, body);
}

export const NOTE_MAX = 500;

/** "12 of 70 lessons signed" */
export const signedLabel = (signed: number, total: number): string => `${signed} of ${total} ${total === 1 ? "lesson" : "lessons"} signed`;

/** An item the lead still has to decide: it has an open task they haven't decided yet. */
export const isWaiting = (entry: SignoffItem): boolean => entry.task_id != null && !entry.decided_by_you;

/** What the lead chose for one waiting item on the page. */
export type Choice = { kind: "keep" } | { kind: "drop"; reasons: RejectReason[]; note: string };

/** The request for the choices (every waiting item is kept unless dropped). */
export function signoffBody(lesson: SignoffLesson, choices: Record<string, Choice>): SignoffIn {
  const approve: string[] = [];
  const reject: SignoffReject[] = [];
  for (const entry of lesson.items) {
    if (!isWaiting(entry)) continue;
    const choice = choices[entry.item.id] ?? { kind: "keep" };
    if (choice.kind === "drop") {
      const note = choice.note.trim();
      reject.push({ item_id: entry.item.id, reasons: choice.reasons, ...(note ? { note } : {}) });
    } else approve.push(entry.item.id);
  }
  return { etag: lesson.etag, approve, reject };
}

/** Dropped items without a reason (the reject needs one). */
export const missingReasons = (body: SignoffIn): string[] => body.reject.filter((r) => r.reasons.length === 0).map((r) => r.item_id);

const items = (n: number): string => `${n} ${n === 1 ? "item" : "items"}`;

/** The confirm step: what will happen, before it does. */
export function confirmText(body: SignoffIn): string {
  const parts = [`${items(body.approve.length)} approved with your signature`];
  if (body.reject.length > 0) parts.push(`${items(body.reject.length)} rejected`);
  return `${parts.join(", ")}. Each item is recorded as its own decision by you; as the lead, your approval verifies it.`;
}

/** The result, in words (announced in the live region). */
export function resultText(out: SignoffOut): string {
  const parts: string[] = [];
  if (out.verified > 0) parts.push(`${items(out.verified)} verified`);
  if (out.approved > 0) parts.push(`${items(out.approved)} approved, waiting for another approval`);
  if (out.rejected > 0) parts.push(`${items(out.rejected)} rejected`);
  if (out.unchanged > 0) parts.push(`${items(out.unchanged)} already decided`);
  const head = parts.length > 0 ? `Lesson signed: ${parts.join(", ")}.` : "Lesson signed: nothing changed.";
  if (out.blocked === 0) return head;
  return `${head} ${items(out.blocked)} ${out.blocked === 1 ? "stays" : "stay"} out of lessons until ${out.blocked === 1 ? "its word is" : "their words are"} verified.`;
}

/** One item's result. */
export function outcomeText(r: SignoffItemResult): string {
  const base: Record<SignoffOutcome, string> = {
    verified: "Verified",
    approved: `Approved: ${r.approvals} of ${r.approvals_needed} approvals`,
    rejected: "Rejected",
    already_verified: "Already verified",
    already_rejected: "Already rejected",
    already_decided: "You decided it before",
  };
  const text = base[r.outcome];
  if (r.blocked_by.length === 0 || r.outcome === "rejected" || r.outcome === "already_rejected") return text;
  return `${text}, but blocked by ${r.blocked_by.length === 1 ? "word" : "words"} ${r.blocked_by.map((b) => b.text).join(", ")}: learners see it once ${r.blocked_by.length === 1 ? "that word is" : "those words are"} verified`;
}

/** The list page's URL. */
export function lessonsHref(lang: string, pendingOnly: boolean): string {
  const q = new URLSearchParams();
  if (lang) q.set("lang", lang);
  if (pendingOnly) q.set("show", "pending");
  const s = q.toString();
  return s ? `/reviewer/lessons?${s}` : "/reviewer/lessons";
}

/** The units with only the lessons that still have pending items (and units left with none dropped). */
export function pendingUnits(units: SignoffUnit[]): SignoffUnit[] {
  return units.map((u) => ({ ...u, lessons: u.lessons.filter((l) => l.pending > 0) })).filter((u) => u.lessons.length > 0);
}
