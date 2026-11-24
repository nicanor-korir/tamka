/**
 * Reviewer recordings (M7-08, docs/05-API.md → Voice), through the same-origin proxy. Reviewer-only
 * code lives here, not in lib/api/client.ts or lib/trust/types.ts, which the lesson route bundles
 * (M7-02 JS budget).
 */
import { API_BASE, APP_VERSION_HEADER, CSRF_COOKIE, asApiError, getJson, postJson, readCookie } from "@/lib/api/client";
import type { AgeRange, ConsentIn, ConsentStatus, LanguageAudio, ListenClip, NeedsAudioPage, Recording, VoiceInfo } from "@/lib/trust/types";

export const AGE_RANGES: readonly AgeRange[] = ["18-24", "25-34", "35-44", "45-54", "55-64", "65+"];

/** A signed-in request with the CSRF header and any body: DELETEs and the raw recording upload. */
async function sendWithCsrf<T>(method: "POST" | "DELETE", path: string, payload?: Blob, contentType?: string): Promise<T> {
  const headers: Record<string, string> = { "X-CSRF-Token": readCookie(CSRF_COOKIE) ?? "", "X-App-Version": APP_VERSION_HEADER };
  if (contentType) headers["Content-Type"] = contentType;
  const res = await fetch(`${API_BASE}${path}`, { method, credentials: "same-origin", headers, body: payload });
  if (!res.ok) throw await asApiError(res);
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export function getVoiceConsent(): Promise<ConsentStatus> {
  return getJson<ConsentStatus>("/reviewer/voice-consent");
}

/** 400 consent_required unless `adult` and `training` are both true. */
export function giveVoiceConsent(body: ConsentIn): Promise<ConsentStatus> {
  return postJson<ConsentStatus>("/reviewer/voice-consent", body);
}

/** Deletes every recording you made and withdraws your consent. */
export function withdrawVoiceConsent(): Promise<{ deleted_recordings: number }> {
  return sendWithCsrf<{ deleted_recordings: number }>("DELETE", "/reviewer/voice-consent");
}

/** What a recording is of: a review task's item or word, or (from "Needs audio") an item or a word. */
export type RecordTarget = { kind: "task" | "item" | "lexeme"; id: string };

export function recordingPath(target: RecordTarget): string {
  const base = target.kind === "task" ? "tasks" : target.kind === "item" ? "items" : "lexemes";
  return `/reviewer/${base}/${encodeURIComponent(target.id)}/recording`;
}

/** The recording is the raw body; the server checks its type by its first bytes and stores it as Opus. */
export function uploadRecording(target: RecordTarget, audio: Blob, contentType: string): Promise<Recording> {
  return sendWithCsrf<Recording>("POST", recordingPath(target), audio, contentType);
}

/** The recorder and listen check for an item or word in the "Needs audio" queue (P2). */
export function getTargetVoice(kind: "item" | "lexeme", id: string): Promise<VoiceInfo> {
  return getJson<VoiceInfo>(`/reviewer/${kind === "item" ? "items" : "lexemes"}/${encodeURIComponent(id)}/voice`);
}

export function getNeedsAudio(lang?: string): Promise<NeedsAudioPage> {
  const q = new URLSearchParams({ limit: "500" });
  if (lang) q.set("lang", lang);
  return getJson<NeedsAudioPage>(`/reviewer/needs-audio?${q.toString()}`);
}

export type Verdict = "sounds_right" | "doesnt_sound_right";

/** A listen check of a synthetic draft (P2): one "Sounds right" makes it servable. */
export function listenCheck(clipId: string, verdict: Verdict, note?: string): Promise<ListenClip> {
  const body = note && note.trim() ? { verdict, note: note.trim() } : { verdict };
  return postJson<ListenClip>(`/reviewer/clips/${encodeURIComponent(clipId)}/listen`, body);
}

/** "Nandi: 12 of 100 words have native audio" (and the lesson items, when there are any). */
export function nativeShare(c: LanguageAudio): string {
  const words = `${c.words_native} of ${c.words} ${c.words === 1 ? "word has" : "words have"} native audio`;
  const items = c.items > 0 ? `; ${c.items_native} of ${c.items} lesson ${c.items === 1 ? "item" : "items"}` : "";
  return `${c.name}: ${words}${items}`;
}

/** The longest note on a listen check (the API's limit). */
export const NOTE_MAX = 280;

/** A recording made for an earlier version of its item still fits: learners hear it again. */
export function confirmRecording(id: string): Promise<Recording> {
  return sendWithCsrf<Recording>("POST", `/reviewer/recordings/${encodeURIComponent(id)}/confirm`);
}

export function deleteRecording(id: string): Promise<void> {
  return sendWithCsrf<void>("DELETE", `/reviewer/recordings/${encodeURIComponent(id)}`);
}

/** What MediaRecorder should produce, in the server's order of preference (Safari only has mp4). */
export const RECORDING_TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"] as const;

export function pickRecordingType(isSupported: (type: string) => boolean): string | undefined {
  return RECORDING_TYPES.find((t) => {
    try {
      return isSupported(t);
    } catch {
      return false;
    }
  });
}

/** The longest take, in seconds. */
export const MAX_SECONDS = 10;
