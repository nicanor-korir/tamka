/**
 * Reviewer sign-up (owner decision 2026-11-23). A coming-soon language whose content waits for
 * native reviewers asks its speakers for help: "Speak Gĩkũyũ? Help us build it" → /reviewers/join.
 * Contract: docs/05-API.md → Reviewer interest. Privacy: docs/09 → Reviewer interest.
 */
import { ApiError, postJson } from "@/lib/api/client";

/** Coming-soon languages that are waiting for native reviewers (their cards recruit speakers). */
export const REVIEWERS_WANTED: ReadonlySet<string> = new Set(["ki"]);

export const NOTE_MAX = 500;

export const reviewerJoinHref = (lang?: string): string => (lang ? `/reviewers/join?lang=${encodeURIComponent(lang)}` : "/reviewers/join");

export const helpWantedCopy = (name: string): string => `Speak ${name}? Help us build it`;

/** The consent checkbox's label. */
export const consentLabel = (name: string): string => `Tamka may email me about reviewing ${name}.`;

/** Under the form: what we keep and for how long (docs/09 → Reviewer interest). */
export const PRIVACY_NOTE =
  "We use your email and note only to contact you about reviewing. We delete them once we've been in touch, or if you say no, and sooner if you ask.";

export interface InterestIn {
  email: string;
  lang: string;
  note: string | null;
  consent: boolean;
}

/** NFC (CLAUDE.md rule 3), trimmed; an empty note is no note. The server normalises again. */
export function interestPayload(form: { email: string; lang: string; note: string; consent: boolean }): InterestIn {
  const note = form.note.normalize("NFC").trim();
  return { email: form.email.normalize("NFC").trim().toLowerCase(), lang: form.lang, note: note || null, consent: form.consent };
}

/** POST /v1/reviewer-interest (204). */
export const submitInterest = (body: InterestIn): Promise<void> => postJson<void>("/reviewer-interest", body);

/** What to tell the person when sending the form fails. */
export function interestErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "rate_limited") return "Thanks, we already have your details. You can send the form again tomorrow.";
    if (error.code === "validation_error") return "That email address doesn't look right. Check it and try again.";
    if (error.code === "consent_required") return "Tick the box so we may email you about reviewing.";
  }
  return "We couldn't send the form. Check your connection and try again.";
}
