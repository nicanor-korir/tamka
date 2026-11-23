/** Reviewer recordings (M7-08, docs/05-API.md → Voice), through the same-origin proxy. */
import { getJson, postJson, sendWithCsrf } from "@/lib/api/client";
import type { ConsentIn, ConsentStatus, Recording } from "@/lib/trust/types";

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
