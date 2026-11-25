/**
 * Reviewer sign-up (owner decision 2026-11-23; P7). Speakers offer to review a language at
 * /reviewers/join; a lead or the owner invites or declines them on /reviewer/applications.
 * Contract: docs/05-API.md → Reviewer interest. Privacy: docs/09 → Reviewer interest.
 */
import { ApiError, postJson } from "@/lib/api/client";

/** Coming-soon languages that are waiting for native reviewers (their cards recruit speakers). */
export const REVIEWERS_WANTED: ReadonlySet<string> = new Set(["ki"]);

/**
 * P7: the languages whose speakers we ask to review across the app (landing, /learn, word pages,
 * /quality, the reviewer gate). Sheng is paused for learners, but its sign-up is open.
 */
export const REVIEW_SIGNUP_LANGS: readonly string[] = ["sw", "kln-nandi", "sheng"];

export const NOTE_MAX = 500;
export const DIALECT_MAX = 80;

export const reviewerJoinHref = (lang?: string): string => (lang ? `/reviewers/join?lang=${encodeURIComponent(lang)}` : "/reviewers/join");

/** Coming-soon language cards ("Speak Gĩkũyũ? Help us build it"). */
export const helpWantedCopy = (name: string): string => `Speak ${name}? Help us build it`;

/** P7 links to the sign-up from a language that is already taught (or paused). */
export const helpReviewCopy = (name: string): string => `Speak ${name}? Help review it`;

/** The consent checkbox's label. */
export const consentLabel = (name: string): string => `Tamka may email me about reviewing ${name}.`;

/** Under the form: what we keep and for how long (docs/09 → Reviewer interest). */
export const PRIVACY_NOTE =
  "We use your details only to contact you about reviewing. We delete them once a lead has invited you or said no, and sooner if you ask.";

/** How well the person speaks the language. Only native and fluent speakers are sent to the API. */
export type Proficiency = "native" | "fluent" | "learning";

export const PROFICIENCY_OPTIONS: ReadonlyArray<{ value: Proficiency; label: string }> = [
  { value: "native", label: "Native speaker" },
  { value: "fluent", label: "Fluent, but not my first language" },
  { value: "learning", label: "Still learning" },
];

/** The polite "not yet" for learners: only native and fluent speakers review. */
export const learningDecline = (name: string): string =>
  `Thank you! For now we only ask native and fluent speakers to review ${name}. Keep learning with Tamka, and come back when you're fluent.`;

/** The hint under "Dialect or area" for a language. English only (no target-language examples). */
export function dialectHint(lang: string): string {
  if (lang === "kln-nandi") return "For Nandi, the area you're from.";
  if (lang === "sheng") return "For Sheng, the city or estate where you speak it.";
  return "Where you grew up speaking it, if your dialect differs from the standard.";
}

export interface InterestIn {
  email: string;
  lang: string;
  proficiency: "native" | "fluent";
  dialect: string | null;
  note: string | null;
  can_record: boolean;
  consent: boolean;
  /** Honeypot (a field people never see); bots that fill it are ignored by the API. */
  website?: string;
}

export interface InterestForm {
  email: string;
  lang: string;
  proficiency: "native" | "fluent";
  dialect: string;
  note: string;
  canRecord: boolean;
  consent: boolean;
  website?: string;
}

/** NFC (CLAUDE.md rule 3), trimmed; empty text is no text. The server normalises again. */
export function interestPayload(form: InterestForm): InterestIn {
  const note = form.note.normalize("NFC").trim();
  const dialect = form.dialect.normalize("NFC").replace(/\s+/g, " ").trim();
  const body: InterestIn = {
    email: form.email.normalize("NFC").trim().toLowerCase(),
    lang: form.lang,
    proficiency: form.proficiency,
    dialect: dialect || null,
    note: note || null,
    can_record: form.canRecord,
    consent: form.consent,
  };
  if (form.website) body.website = form.website;
  return body;
}

/** POST /v1/reviewer-interest (204). */
export const submitInterest = (body: InterestIn): Promise<void> => postJson<void>("/reviewer-interest", body);

/** What to tell the person when sending the form fails. */
export function interestErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "rate_limited") return "Thanks, we already have your details. You can send the form again tomorrow.";
    if (error.code === "validation_error") return "Something in the form doesn't look right. Check your email address and try again.";
    if (error.code === "consent_required") return "Tick the box so we may email you about reviewing.";
  }
  return "We couldn't send the form. Check your connection and try again.";
}
