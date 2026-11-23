/**
 * Reviewer recordings (M7-08, docs/05-API.md → Voice), through the same-origin proxy. Reviewer-only
 * code lives here, not in lib/api/client.ts or lib/trust/types.ts, which the lesson route bundles
 * (M7-02 JS budget).
 */
import { API_BASE, APP_VERSION_HEADER, CSRF_COOKIE, asApiError, getJson, postJson, readCookie } from "@/lib/api/client";
import type { AgeRange, ConsentIn, ConsentStatus, Recording } from "@/lib/trust/types";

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

/** The recording is the raw body; the server checks its type by its first bytes. */
export function uploadRecording(taskId: string, audio: Blob, contentType: string): Promise<Recording> {
  return sendWithCsrf<Recording>("POST", `/reviewer/tasks/${encodeURIComponent(taskId)}/recording`, audio, contentType);
}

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
