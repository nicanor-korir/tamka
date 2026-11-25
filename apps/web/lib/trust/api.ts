/** Browser calls for the trust loop (docs/05-API.md → Trust loop), through the same-origin proxy. */
import { getJson, postJson } from "@/lib/api/client";
import type { DecisionIn, DecisionOut, Notification, Queue, ReportCreated, ReportReason, SuggestionIn, SuggestionOut, TaskDetail } from "./types";

export function postReport(body: { item_id: string; reason: ReportReason; details?: string }): Promise<ReportCreated> {
  return postJson<ReportCreated>("/reports", body);
}

export async function getNotifications(): Promise<Notification[]> {
  return (await getJson<{ notifications: Notification[] }>("/notifications")).notifications;
}

export function markSeen(ids: string[]): Promise<void> {
  return postJson<void>("/notifications/seen", { ids });
}

export const QUEUE_LIMIT = 50;

/** `kind`: "item" (lesson items) or "lexeme" (words); omitted = everything. */
export type QueueKind = "" | "item" | "lexeme";

export function getQueue(lang?: string, kind: QueueKind = ""): Promise<Queue> {
  const q = new URLSearchParams({ limit: String(QUEUE_LIMIT) });
  if (lang) q.set("lang", lang);
  if (kind) q.set("kind", kind);
  return getJson<Queue>(`/reviewer/queue?${q.toString()}`);
}

/** A page of the word queue (R-10): `params` from lib/trust/words.ts → wordQueueParams. */
export function getWordQueue(params: URLSearchParams): Promise<Queue> {
  return getJson<Queue>(`/reviewer/queue?${params.toString()}`);
}

export function getTask(id: string): Promise<TaskDetail> {
  return getJson<TaskDetail>(`/reviewer/tasks/${encodeURIComponent(id)}`);
}

export function decide(id: string, body: DecisionIn): Promise<DecisionOut> {
  return postJson<DecisionOut>(`/reviewer/tasks/${encodeURIComponent(id)}/decision`, body);
}

/** "Suggest a word" (M7-07): a pending word in one of your languages; another reviewer checks it. */
export function suggestWord(body: SuggestionIn): Promise<SuggestionOut> {
  return postJson<SuggestionOut>("/reviewer/lexemes", body);
}
